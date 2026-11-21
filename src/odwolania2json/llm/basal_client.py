"""Klient modelu decyzyjnego Basal (README 5.1, 7). Własność: WP2 (wersja robocza, do uzgodnienia z WP2).

``POST {base_url}/v1/systemone`` z jednym pytaniem typu ``choice``: opcje to klucze
``criteria`` z opisami, odpowiedź to skalibrowane prawdopodobieństwa wszystkich opcji.
Ustawienia w ``config/app.yaml`` pod ``decision.basal``: ``base_url`` (może zawierać
``${ZMIENNA}``), ``api_key_env``, ``timeout_s``, ``max_retries``.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from ..models import DecisionUnavailable, LLMUnavailable, Option
from .llm_client import expand_url

_RETRY_STATUS = frozenset({401, 404, 408, 429, 500, 502, 503, 504})


class BasalDecisionClient:
    def __init__(
        self,
        settings: dict[str, Any],
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        try:
            self._url = expand_url(str(settings["base_url"])) + "/v1/systemone"
        except (KeyError, LLMUnavailable) as exc:
            raise DecisionUnavailable(f"decision.basal.base_url: {exc}") from exc
        key = os.environ.get(str(settings.get("api_key_env", "BASAL_API_KEY")))
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._http = httpx.Client(
            headers=headers, timeout=float(settings.get("timeout_s", 60)), transport=transport
        )
        self._retries = int(settings.get("max_retries", 3))
        self._sleep = sleep
        self.name = str(settings.get("model", "basal"))

    def choose(self, text: str, question: str, options: Sequence[Option]) -> dict[str, float]:
        criteria = {
            o.id: f"{o.label}. {o.description}".strip(" .") if o.description else o.label
            for o in options
        }
        body = {
            "state": text,
            "questions": {"q": {"type": "choice", "instructions": question, "criteria": criteria}},
            "lang": "pl",
        }
        last = "brak odpowiedzi"
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(min(10.0, 0.5 * 2**attempt))
            try:
                resp = self._http.post(self._url, json=body)
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
                continue
            if resp.status_code == 200:
                probs = resp.json()["answers"]["q"]["probabilities"]
                return {o.id: float(probs.get(o.id, 0.0)) for o in options}
            last = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code not in _RETRY_STATUS:
                break
        raise DecisionUnavailable(f"Basal: {last}")
