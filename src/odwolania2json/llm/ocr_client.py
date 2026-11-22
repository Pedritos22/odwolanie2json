"""Klienci OCR (ADR-2, README 5.2): wspólny cache, wybór backendu i klient endpointu. Własność: WP1.

Backend ``tesseract`` działa lokalnie (``ocr_tesseract.py``). Backend ``endpoint`` wysyła
obraz strony do modelu VLM za API zgodnym z OpenAI (np. vLLM z LightOnOCR), bez promptu
tekstowego, jak w karcie modelu, zamienia Markdown na zwykły tekst i liczy pewność
z logprobs. Odpowiedzi obu backendów trzymamy w cache na dysku.
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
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
from PIL import Image, UnidentifiedImageError

from ..models import OCRClient, OCRResult, OCRUnavailable
from ..registry import AppConfig, OcrConfig, OcrEndpointConfig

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
        ep = cfg.endpoint
        if not (ep.base_url and ep.model):
            raise ValueError("klient OCR wymaga ocr.endpoint.base_url i ocr.endpoint.model")
        self.cfg: OcrEndpointConfig = ep
        self.name = f"{ep.model}@{(ep.revision or 'main')[:12]}"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(
            base_url=_expand_url(ep.base_url) + "/",
            headers=headers,
            timeout=ep.timeout_s,
            transport=transport,
        )
        self._sleep = sleep
        params = ep.model_dump(
            include={"model", "revision", "max_tokens", "temperature", "top_p", "seed"}
        )
        if ep.max_side_px is not None:  # inny obraz wejściowy = inny wpis w cache
            params["max_side_px"] = ep.max_side_px
        self._cache = OcrCache(cfg.cache_dir, {"backend": "endpoint", **params})
        self._logprobs = True  # wyłączane, jeśli endpoint ich nie obsługuje

    def close(self) -> None:
        self._http.close()

    # --- OCRClient ---------------------------------------------------------------

    def recognize(self, image_png: bytes) -> OCRResult:
        return self._cache.recognize(image_png, self._call)

    # --- HTTP --------------------------------------------------------------------

    def _payload(self, image_png: bytes) -> dict[str, Any]:
        image_png = fit_png(image_png, self.cfg.max_side_px)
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


class OcrCache:
    """Cache surowych odpowiedzi OCR na dysku, wspólny dla wszystkich silników.

    Klucz: skrót obrazu strony i parametry silnika. Surowa odpowiedź to
    ``{"markdown" albo "text", "confidence", "finish_reason"}``. Tekst z Markdownu liczymy
    przy odczycie, więc poprawka konwersji nie wymaga czyszczenia cache.
    """

    def __init__(self, cache_dir: str | None, params: dict[str, Any]):
        self.dir = Path(cache_dir) if cache_dir else None
        self.params = params  # wszystko, co zmienia wynik dla tego samego obrazu

    def recognize(self, image_png: bytes, call: Callable[[bytes], dict[str, Any]]) -> OCRResult:
        key = self.key(image_png)
        cached = self.get(key)
        if cached is not None:
            return to_result(cached, cached=True)
        raw = call(image_png)
        self.put(key, raw)
        return to_result(raw, cached=False)

    def key(self, image_png: bytes) -> str:
        params = {"image": hashlib.sha256(image_png).hexdigest(), **self.params}
        return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()

    def _path(self, key: str) -> Path | None:
        return self.dir / key[:2] / f"{key}.json" if self.dir else None

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if path is None or not path.exists():
            return None
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, key: str, raw: dict[str, Any]) -> None:
        path = self._path(key)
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


def to_result(raw: dict[str, Any], *, cached: bool) -> OCRResult:
    confidence = raw.get("confidence")
    if "text" in raw:  # silnik zwraca zwykły tekst (Tesseract)
        text = plain_text(raw["text"] or "")
    else:
        text = markdown_to_text(raw.get("markdown") or "")
    return OCRResult(
        text=text,
        confidence=round(confidence, 4) if confidence is not None else None,
        finish_reason=raw.get("finish_reason"),
        cached=cached,
    )


def plain_text(text: str) -> str:
    """Zwykły tekst z OCR: końce linii, białe znaki na końcach wierszy, puste linie, NFC."""
    text = text.replace("\r\n", "\n").replace("\f", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return unicodedata.normalize("NFC", text)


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


def _expand_url(url: str) -> str:
    """Rozwija ``${ZMIENNA}`` ze środowiska (adres endpointu w .env, jak przy LLM)."""
    expanded = os.path.expandvars(url)
    if "$" in expanded:
        raise OCRUnavailable(f"nie ustawiono zmiennej w adresie OCR: {url} (sprawdź .env)")
    return expanded.rstrip("/")


def fit_png(image_png: bytes, max_side: int | None) -> bytes:
    """Obraz zmniejszony tak, by dłuższy bok miał co najwyżej ``max_side`` px.

    Render strony jest pod Tesseracta (300 DPI, do 3508 px). Model VLM dostaje obraz w rozmiarze
    z karty modelu: większy to kilka razy więcej tokenów obrazu i ryzyko przekroczenia kontekstu
    (2210 tokenów przy 1540 px, ok. 9 tys. przy 3508 px). Nieczytelne bajty idą bez zmian.
    """
    if max_side is None:
        return image_png
    try:
        with Image.open(io.BytesIO(image_png)) as img:
            if max(img.size) <= max_side:
                return image_png
            scale = max_side / max(img.size)
            small = img.convert("RGB").resize(
                (max(1, round(img.size[0] * scale)), max(1, round(img.size[1] * scale))),
                Image.Resampling.LANCZOS,
            )
    except (UnidentifiedImageError, OSError):
        return image_png
    out = io.BytesIO()
    small.save(out, format="PNG")
    return out.getvalue()


class FallbackOcrClient:
    """Endpoint OCR z lokalnym zapasem (``ocr.fallback``, README 5.2).

    Pusta odpowiedź endpointu: ta strona idzie do zapasu. Awaria endpointu (sieć, timeout po
    ponowieniach, błąd serwera): ta i każda następna strona przebiegu idzie już tylko do zapasu,
    żeby martwe API nie kosztowało ``timeout_s`` × ponowienia na każdej stronie.
    """

    def __init__(self, primary: OCRClient, fallback: OCRClient):
        self.primary = primary
        self.fallback = fallback
        self.name = f"{primary.name}|{fallback.name}"
        self.primary_down = False

    def recognize(self, image_png: bytes) -> OCRResult:
        if not self.primary_down:
            try:
                res = self.primary.recognize(image_png)
            except OCRUnavailable as exc:
                self.primary_down = True
                log.warning(
                    "endpoint OCR niedostępny (%s): dalej OCR lokalny (%s)", exc, self.fallback.name
                )
            else:
                if res.text.strip():
                    return res
                log.warning(
                    "endpoint OCR zwrócił pusty tekst: ta strona przez %s", self.fallback.name
                )
        return self.fallback.recognize(image_png)

    def close(self) -> None:
        for client in (self.primary, self.fallback):
            if hasattr(client, "close"):
                client.close()


# --- fabryka -------------------------------------------------------------------------------


def make_ocr_client(cfg: AppConfig) -> OCRClient | None:
    """Klient z ``config/app.yaml``. ``None``, gdy OCR jest wyłączony (README 7)."""
    if not cfg.ocr.enabled:
        return None
    if cfg.ocr.backend == "tesseract":
        from .ocr_tesseract import TesseractOcrClient

        return TesseractOcrClient(cfg.ocr)
    ep = cfg.ocr.endpoint
    api_key = os.environ.get(ep.api_key_env) or None
    if api_key is None:
        log.warning(
            "brak klucza OCR w zmiennej %s: zapytania pójdą bez autoryzacji", ep.api_key_env
        )
    if cfg.ocr.fallback != "tesseract":
        return VlmOcrClient(cfg.ocr, api_key)
    from .ocr_tesseract import TesseractOcrClient

    local = TesseractOcrClient(cfg.ocr)
    try:
        return FallbackOcrClient(VlmOcrClient(cfg.ocr, api_key), local)
    except (OCRUnavailable, ValueError) as exc:  # brak adresu w .env: od razu lokalnie
        log.warning("endpoint OCR nieskonfigurowany (%s): OCR lokalny", exc)
        return local


def with_overrides(
    cfg: AppConfig,
    *,
    backend: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    revision: str | None = None,
    no_cache: bool = False,
) -> AppConfig:
    """Config z włączonym OCR i nadpisaniami z wiersza poleceń (smoke, ewaluacja).

    ``base_url`` bez ``backend`` oznacza backend ``endpoint``. Błędny wynik zgłasza
    ``ValueError`` z walidacji configu.
    """
    ocr = cfg.ocr.model_dump()
    ocr["enabled"] = True
    ocr["backend"] = backend or ("endpoint" if base_url else ocr["backend"])
    for key, value in (("base_url", base_url), ("model", model), ("revision", revision)):
        if value:
            ocr["endpoint"][key] = value
    if no_cache:
        ocr["cache_dir"] = None
    return cfg.model_copy(update={"ocr": type(cfg.ocr).model_validate(ocr)})
