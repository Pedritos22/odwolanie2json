"""Klient endpointu OCR zgodnego z OpenAI (vLLM z LightOnOCR, ADR-2, README 5.2). Własność: WP1.

Wysyła jeden obraz strony na zapytanie, bez promptu tekstowego (tak jak w karcie modelu),
zamienia Markdown z odpowiedzi na zwykły tekst i liczy pewność z logprobs. Odpowiedzi
trzyma w cache na dysku, więc powtórna ewaluacja nie odpytuje endpointu.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import math
import os
import re
import tempfile
import time
import unicodedata
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx

from ..models import OCRResult, OCRUnavailable
from ..registry import AppConfig, OcrConfig

log = logging.getLogger(__name__)

_RETRY_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
_MAX_BACKOFF_S = 30.0


class VlmOcrClient:
    """Implementacja ``OCRClient`` dla modeli OCR typu VLM serwowanych przez vLLM."""

    def __init__(
        self,
        cfg: OcrConfig,
        api_key: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not (cfg.base_url and cfg.model):
            raise ValueError("klient OCR wymaga ocr.base_url i ocr.model")
        self.cfg = cfg
        self.name = f"{cfg.model}@{(cfg.revision or 'main')[:12]}"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(
            base_url=cfg.base_url.rstrip("/") + "/",
            headers=headers,
            timeout=cfg.timeout_s,
            transport=transport,
        )
        self._sleep = sleep
        self._cache_dir = Path(cfg.cache_dir) if cfg.cache_dir else None
        self._logprobs = True  # wyłączane, jeśli endpoint ich nie obsługuje

    def close(self) -> None:
        self._http.close()

    # --- OCRClient ---------------------------------------------------------------

    def recognize(self, image_png: bytes) -> OCRResult:
        key = self._cache_key(image_png)
        cached = self._cache_read(key)
        if cached is not None:
            return _to_result(cached, cached=True)
        raw = self._call(image_png)
        self._cache_write(key, raw)
        return _to_result(raw, cached=False)

    # --- HTTP --------------------------------------------------------------------

    def _payload(self, image_png: bytes) -> dict[str, Any]:
        url = "data:image/png;base64," + base64.b64encode(image_png).decode("ascii")
        body: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": [
                {"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}]}
            ],
            "max_tokens": self.cfg.max_tokens,
            "temperature": self.cfg.temperature,
            "top_p": self.cfg.top_p,
        }
        if self.cfg.seed is not None:
            body["seed"] = self.cfg.seed
        if self._logprobs:
            body["logprobs"] = True
        return body

    def _call(self, image_png: bytes) -> dict[str, Any]:
        attempts = self.cfg.max_retries + 1
        last_error = "brak odpowiedzi"
        attempt = 0
        while attempt < attempts:
            if attempt:
                self._sleep(min(_MAX_BACKOFF_S, 2.0 ** (attempt - 1)))
            attempt += 1
            try:
                resp = self._http.post("chat/completions", json=self._payload(image_png))
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if resp.status_code == 200:
                return _parse_response(resp)
            if resp.status_code == 400 and self._logprobs and "logprob" in resp.text.lower():
                log.warning("endpoint OCR nie obsługuje logprobs: pewność stron będzie pusta")
                self._logprobs = False
                attempt -= 1  # to nie była awaria endpointu, ponawiamy bez logprobs i bez czekania
                continue
            last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code in (401, 403):
                raise OCRUnavailable(f"{last_error} (sprawdź {self.cfg.api_key_env})")
            if resp.status_code not in _RETRY_STATUS:
                raise OCRUnavailable(last_error)
        raise OCRUnavailable(f"{last_error} (po {attempts} próbach)")

    # --- cache ---------------------------------------------------------------------

    def _cache_key(self, image_png: bytes) -> str:
        params = {
            "image": hashlib.sha256(image_png).hexdigest(),
            "model": self.cfg.model,
            "revision": self.cfg.revision,
            "max_tokens": self.cfg.max_tokens,
            "temperature": self.cfg.temperature,
            "top_p": self.cfg.top_p,
            "seed": self.cfg.seed,
        }
        return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()

    def _cache_path(self, key: str) -> Path | None:
        return self._cache_dir / key[:2] / f"{key}.json" if self._cache_dir else None

    def _cache_read(self, key: str) -> dict[str, Any] | None:
        path = self._cache_path(key)
        if path is None or not path.exists():
            return None
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def _cache_write(self, key: str, raw: dict[str, Any]) -> None:
        path = self._cache_path(key)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as tmp:
            json.dump(raw, tmp, ensure_ascii=False)
        os.replace(tmp.name, path)


def _parse_response(resp: httpx.Response) -> dict[str, Any]:
    """Z odpowiedzi chat/completions zostawia tylko to, co trafia do cache."""
    try:
        choice = resp.json()["choices"][0]
        content = choice["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise OCRUnavailable(f"niepoprawna odpowiedź endpointu OCR: {resp.text[:200]}") from exc
    logprobs = [
        t["logprob"]
        for t in ((choice.get("logprobs") or {}).get("content") or [])
        if isinstance(t, dict) and isinstance(t.get("logprob"), int | float)
    ]
    confidence = math.exp(sum(logprobs) / len(logprobs)) if logprobs else None
    return {
        "markdown": content,
        "confidence": confidence,
        "finish_reason": choice.get("finish_reason"),
    }


def _to_result(raw: dict[str, Any], *, cached: bool) -> OCRResult:
    confidence = raw.get("confidence")
    return OCRResult(
        text=markdown_to_text(raw.get("markdown") or ""),
        confidence=round(confidence, 4) if confidence is not None else None,
        finish_reason=raw.get("finish_reason"),
        cached=cached,
    )


# --- Markdown → tekst ------------------------------------------------------------------


class _TableText(HTMLParser):
    """Tabela HTML jako wiersze tekstu, komórki rozdzielone dwiema spacjami."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def text(self) -> str:
        return "\n".join("  ".join(c for c in row if c) for row in self.rows if any(row))


def _html_table(match: re.Match[str]) -> str:
    parser = _TableText()
    parser.feed(match.group(0))
    parser.close()
    return "\n" + parser.text() + "\n"


_TABLE_HTML = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)
_PIPE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)(\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?){3})?")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]*)\)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_QUOTE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$", re.MULTILINE)
_BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", re.DOTALL)
_ITALIC = re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])")
_SUPERSCRIPT = re.compile(r"\$\s*\^\{?([^}$]{1,8})\}?\s*\$")
_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>$])")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def markdown_to_text(markdown: str) -> str:
    """Markdown/HTML z modelu OCR → zwykły tekst o układzie zbliżonym do warstwy tekstowej PDF-a."""
    text = markdown.replace("\r\n", "\n")
    text = _TABLE_HTML.sub(_html_table, text)
    text = _BR.sub("\n", text)
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|") and _PIPE_SEPARATOR.match(stripped):
            continue
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            cells = [c.strip() for c in stripped[1:-1].split("|")]
            line = "  ".join(c for c in cells if c)
        lines.append(line)
    text = "\n".join(lines)
    text = _MD_IMAGE.sub("", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _RULE.sub("", text)
    text = _HEADING.sub("", text)
    text = _QUOTE.sub("", text)
    text = _BOLD.sub(r"\2", text)
    text = _ITALIC.sub(r"\1", text)
    text = _SUPERSCRIPT.sub(r"\1", text)
    text = _ESCAPE.sub(r"\1", text)
    text = html.unescape(text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return unicodedata.normalize("NFC", text)


# --- fabryka -------------------------------------------------------------------------------


def make_ocr_client(cfg: AppConfig) -> VlmOcrClient | None:
    """Klient z ``config/app.yaml``. ``None``, gdy OCR jest wyłączony (README 7)."""
    if not cfg.ocr.enabled:
        return None
    api_key = os.environ.get(cfg.ocr.api_key_env) or None
    if api_key is None:
        log.warning(
            "brak klucza OCR w zmiennej %s: zapytania pójdą bez autoryzacji", cfg.ocr.api_key_env
        )
    return VlmOcrClient(cfg.ocr, api_key)
