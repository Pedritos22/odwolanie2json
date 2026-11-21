"""Klient generatywnego LLM z odpowiedzią w JSON (ADR-1, README 5.1). Własność: WP3.

Dwa warianty API, ten sam kontrakt ``LLMClient.complete_json``:
- ``openai``: ``POST {base_url}/v1/chat/completions`` z ``response_format``,
- ``ollama``: ``POST {base_url}/api/chat`` z ``format`` i ``options.num_ctx``. Przez API
  zgodne z OpenAI Ollama nie pozwala ustawić okna kontekstu i po cichu obcina długi
  prompt (zmierzone: 26 tys. znaków → 2 tys. tokenów), dlatego dla Ollamy używamy
  natywnego API.

Odpowiedzi trzymamy w cache na dysku: klucz to cały request, więc powtórna ewaluacja
nie odpytuje endpointu. Ponawiamy także 401 i 404, bo proxy przed modelem bywa
niestabilne (README 11).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..models import LLMResponse, LLMUnavailable
from ..registry import AppConfig, LlmConfig

log = logging.getLogger(__name__)

_RETRY_STATUS = frozenset({401, 404, 408, 409, 425, 429, 500, 502, 503, 504})
_MAX_BACKOFF_S = 20.0


def expand_url(url: str) -> str:
    """Rozwija ``${ZMIENNA}`` ze środowiska. Nierozwinięta zmienna to błąd configu."""
    expanded = os.path.expandvars(url)
    if "$" in expanded:
        raise LLMUnavailable(f"nie ustawiono zmiennej w adresie API: {url} (sprawdź .env)")
    return expanded.rstrip("/")


class ChatLLMClient:
    """Implementacja ``LLMClient`` dla Ollamy i API zgodnego z OpenAI."""

    def __init__(
        self,
        cfg: LlmConfig,
        api_key: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not (cfg.base_url and cfg.model):
            raise ValueError("klient LLM wymaga llm.base_url i llm.model")
        self.cfg = cfg
        self.name = cfg.model
        self._base_url = expand_url(cfg.base_url)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(headers=headers, timeout=cfg.timeout_s, transport=transport)
        self._sleep = sleep
        self._cache_dir = Path(cfg.cache_dir) if cfg.cache_dir else None

    def close(self) -> None:
        self._http.close()

    # --- LLMClient ---------------------------------------------------------------

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        url, body = self._request(system, user, schema)
        key = hashlib.sha256(json.dumps([url, body], sort_keys=True).encode()).hexdigest()
        cached = self._cache_get(key)
        if cached is not None and "payload" in cached:  # starszy format wpisu = brak w cache
            return LLMResponse(cached["payload"], cached.get("usage", {}), cached=True)
        content, usage = self._post(url, body)
        data = parse_json(content)
        self._cache_put(key, {"payload": data, "usage": usage})
        return LLMResponse(data, usage, cached=False)

    # --- HTTP --------------------------------------------------------------------

    def _request(
        self, system: str, user: str, schema: dict[str, Any] | None
    ) -> tuple[str, dict[str, Any]]:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        mode = self.cfg.json_mode if schema is not None else "object"
        if self.cfg.api == "ollama":
            options: dict[str, Any] = {"temperature": self.cfg.temperature}
            if self.cfg.num_ctx:
                options["num_ctx"] = self.cfg.num_ctx
            body: dict[str, Any] = {
                "model": self.cfg.model,
                "messages": messages,
                "stream": False,
                "options": options,
            }
            if mode == "schema":
                body["format"] = schema
            elif mode == "object":
                body["format"] = "json"
            return f"{self._base_url}/api/chat", body
        body = {"model": self.cfg.model, "messages": messages, "temperature": self.cfg.temperature}
        if mode == "schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "wynik", "schema": schema},
            }
        elif mode == "object":
            body["response_format"] = {"type": "json_object"}
        return f"{self._base_url}/v1/chat/completions", body

    def _post(self, url: str, body: dict[str, Any]) -> tuple[str, dict[str, int]]:
        attempts = self.cfg.max_retries + 1
        last_error = "brak odpowiedzi"
        for attempt in range(attempts):
            if attempt:
                self._sleep(min(_MAX_BACKOFF_S, 0.5 * 2**attempt))
            try:
                resp = self._http.post(url, json=body)
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if resp.status_code == 200:
                try:
                    return _content(resp.json(), self.cfg.api)
                except (ValueError, KeyError, IndexError, TypeError):
                    last_error = f"niepoprawna odpowiedź: {resp.text[:200]}"
                    continue
            last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code not in _RETRY_STATUS:
                break
        raise LLMUnavailable(f"{last_error} (po {attempts} próbach, {self.cfg.api_key_env}?)")

    # --- cache ---------------------------------------------------------------------

    def _cache_path(self, key: str) -> Path | None:
        return self._cache_dir / key[:2] / f"{key}.json" if self._cache_dir else None

    def _cache_get(self, key: str) -> dict[str, Any] | None:
        path = self._cache_path(key)
        if path is None or not path.exists():
            return None
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def _cache_put(self, key: str, value: dict[str, Any]) -> None:
        path = self._cache_path(key)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as tmp:
            json.dump(value, tmp, ensure_ascii=False)
        os.replace(tmp.name, path)


def _content(payload: dict[str, Any], api: str) -> tuple[str, dict[str, int]]:
    if api == "ollama":
        usage = {
            "prompt_tokens": int(payload.get("prompt_eval_count") or 0),
            "completion_tokens": int(payload.get("eval_count") or 0),
        }
        return payload["message"]["content"], usage
    usage = payload.get("usage") or {}
    return payload["choices"][0]["message"]["content"], {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def parse_json(content: str) -> dict[str, Any]:
    """JSON z odpowiedzi; toleruje otoczkę tekstową albo blok ```json```."""
    try:
        data = json.loads(content)
    except ValueError:
        m = _JSON_BLOCK.search(content)
        if m is None:
            raise LLMUnavailable(f"odpowiedź LLM nie zawiera JSON-a: {content[:200]}") from None
        try:
            data = json.loads(m.group(0))
        except ValueError as exc:
            raise LLMUnavailable(f"niepoprawny JSON z LLM: {content[:200]}") from exc
    if not isinstance(data, dict):
        raise LLMUnavailable(f"LLM zwrócił {type(data).__name__}, oczekiwano obiektu")
    return data


def make_llm_client(cfg: AppConfig) -> ChatLLMClient | None:
    """Klient z ``config/app.yaml``. ``None``, gdy LLM wyłączony albo źle skonfigurowany."""
    if not cfg.llm.enabled:
        return None
    try:
        return ChatLLMClient(cfg.llm, os.environ.get(cfg.llm.api_key_env) or None)
    except LLMUnavailable as exc:
        log.warning("LLM niedostępny: %s", exc)
        return None
