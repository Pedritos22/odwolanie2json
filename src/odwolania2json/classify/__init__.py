"""Krok 2 pipeline'u: typ dokumentu albo „nie udało się dopasować typu” (README 5). Własność: WP2.

Wersja minimalna do pierwszego przebiegu end-to-end (do uzgodnienia z WP2): opcje to typy
z rejestru (opis i ``not_this`` z YAML) plus „żaden z powyższych”. Decyzję podejmuje
``DecisionClient`` z configu. Przy awarii API przechodzimy na słowa kluczowe. Nazwa pliku
nigdy nie jest cechą (Z1).
"""

from __future__ import annotations

import logging

from ..llm.decision import KeywordDecisionClient
from ..models import (
    NONE_OPTION_ID,
    Classification,
    DecisionClient,
    DecisionUnavailable,
    Document,
    Option,
)
from ..registry import AppConfig, Registry

log = logging.getLogger(__name__)

QUESTION = "Jakiego rodzaju jest ten dokument? Wybierz dokładnie jedną odpowiedź."


def options(registry: Registry, cfg: AppConfig) -> list[Option]:
    opts = []
    for dt in registry.types.values():
        c = dt.classification
        desc = " ".join(c.description.split())
        if c.not_this:
            desc += " To NIE jest: " + " ".join(c.not_this.split())
        opts.append(Option(dt.id, dt.label, desc, c.keywords))
    opts.append(Option(NONE_OPTION_ID, "Żaden z powyższych", cfg.decision.none_description))
    return opts


def classification_text(doc: Document, max_chars: int) -> str:
    text = "\n\n".join(p.text.strip() for p in doc.pages[:2] if p.text.strip())
    return text[:max_chars]


def classify(
    doc: Document, registry: Registry, cfg: AppConfig, decision: DecisionClient
) -> Classification:
    text = classification_text(doc, cfg.decision.max_text_chars)
    if not text.strip():
        return Classification(None, 1.0, {NONE_OPTION_ID: 1.0}, "empty", "brak tekstu")
    opts = options(registry, cfg)
    method = decision.name
    try:
        scores = decision.choose(text, QUESTION, opts)
    except DecisionUnavailable as exc:
        log.warning("model decyzyjny niedostępny (%s): słowa kluczowe", exc)
        fallback = KeywordDecisionClient()
        scores, method = fallback.choose(text, QUESTION, opts), fallback.name
    best_type = max((k for k in scores if k != NONE_OPTION_ID), key=lambda k: scores[k])
    p_none = scores.get(NONE_OPTION_ID, 0.0)
    # „żaden” musi wyraźnie wygrać: na danych pozytywy mają przewagę „żadnego” najwyżej 0.16,
    # a negatywy co najmniej 0.56 (eval/classify_eval.py, Basal)
    if p_none - scores[best_type] > cfg.decision.none_margin:
        return Classification(
            None, p_none, scores, method, f"najbliżej: {best_type}, p={scores[best_type]:.2f}"
        )
    return Classification(best_type, scores[best_type], scores, method)
