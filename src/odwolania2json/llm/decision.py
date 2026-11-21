"""Zastępcze modele decyzyjne (README 7): słowa kluczowe i LLM. Własność: WP3.

Właściwy model decyzyjny to Basal (``llm/basal_client.py``, WP2). Do czasu jego wpięcia
klasyfikacja i pola ``choice`` korzystają z tych klientów. ``KeywordDecisionClient`` działa
bez API i jest zapasem, gdy endpoint nie odpowiada.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

from ..models import (
    NONE_OPTION_ID,
    Clients,
    DecisionClient,
    DecisionUnavailable,
    LLMClient,
    LLMUnavailable,
    Option,
)
from ..registry import AppConfig
from .llm_client import make_llm_client

log = logging.getLogger(__name__)


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


class KeywordDecisionClient:
    """Rozkład ze zliczenia słów kluczowych opcji. Opcja bez trafień dostaje mały wynik bazowy."""

    name = "keywords"

    def __init__(self, none_weight: float = 1.0):
        self.none_weight = none_weight

    def choose(self, text: str, question: str, options: Sequence[Option]) -> dict[str, float]:
        flat = _fold(text)
        scores: dict[str, float] = {}
        for o in options:
            if o.id == NONE_OPTION_ID:
                scores[o.id] = self.none_weight
                continue
            hits = sum(1 for k in o.keywords if _fold(k) in flat)
            scores[o.id] = float(hits)
        total = sum(scores.values())
        if total <= 0:
            return {o.id: 1.0 / len(options) for o in options}
        return {k: v / total for k, v in scores.items()}


class LLMDecisionClient:
    """Wybór opcji przez generatywny LLM ze schematem ``enum``. Rozkład jest jednopunktowy."""

    def __init__(self, llm: LLMClient):
        self.llm = llm
        self.name = f"llm:{llm.name}"

    def choose(self, text: str, question: str, options: Sequence[Option]) -> dict[str, float]:
        listing = "\n".join(
            f"- {o.id}: {o.label}" + (f". {o.description}" if o.description else "")
            for o in options
        )
        system = (
            "Jesteś klasyfikatorem dokumentów. Odpowiadasz wyłącznie JSON-em zgodnym ze schematem.\n"
            f"{question}\nMożliwe odpowiedzi (identyfikator: opis):\n{listing}"
        )
        schema = {
            "type": "object",
            "properties": {"wybor": {"enum": [o.id for o in options]}},
            "required": ["wybor"],
        }
        try:
            data = self.llm.complete_json(system, f'Tekst:\n"""\n{text}\n"""', schema).data
        except LLMUnavailable as exc:
            raise DecisionUnavailable(str(exc)) from exc
        picked = data.get("wybor")
        if picked not in {o.id for o in options}:
            raise DecisionUnavailable(f"LLM zwrócił nieznaną opcję: {picked!r}")
        return {o.id: 1.0 if o.id == picked else 0.0 for o in options}


def make_clients(cfg: AppConfig, *, use_api: bool = True) -> Clients:
    """Klienci z ``config/app.yaml``. Bez API: słowa kluczowe i brak LLM (README 5)."""
    llm = make_llm_client(cfg) if use_api else None
    decision: DecisionClient = KeywordDecisionClient()
    if use_api and cfg.decision.backend == "llm":
        if llm is None:
            log.warning("decision.backend: llm, ale LLM jest wyłączony: używam słów kluczowych")
        else:
            decision = LLMDecisionClient(llm)
    elif use_api and cfg.decision.backend == "basal":
        from .basal_client import BasalDecisionClient

        try:
            decision = BasalDecisionClient(cfg.decision.basal)
        except DecisionUnavailable as exc:
            log.warning("Basal niedostępny (%s): używam słów kluczowych", exc)
    return Clients(decision=decision, llm=llm)
