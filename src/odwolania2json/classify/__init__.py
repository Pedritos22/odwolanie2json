"""Krok 2 pipeline'u: typ dokumentu albo „nie udało się dopasować typu” (README 5). Własność: WP2.

Wersja minimalna do pierwszego przebiegu end-to-end (do uzgodnienia z WP2): opcje to typy
z rejestru (opis i ``not_this`` z YAML) plus „żaden z powyższych”. Decyzję podejmuje
``DecisionClient`` z configu. Przy awarii API przechodzimy na słowa kluczowe. Nazwa pliku
nigdy nie jest cechą (Z1).

Niepewność (``decision.uncertain``, README 4.3): typ jest oznaczany jako niepewny, gdy
„żaden” jest blisko wygranej, gdy sam początek dokumentu daje inną decyzję (drugi widok)
albo gdy decydowały słowa kluczowe zamiast modelu decyzyjnego.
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
KEYWORDS = KeywordDecisionClient.name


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


def _decide(scores: dict[str, float], none_margin: float) -> tuple[str | None, str, float]:
    """(typ albo None, najlepszy typ, p(żaden) − p(najlepszy typ))."""
    best_type = max((k for k in scores if k != NONE_OPTION_ID), key=lambda k: scores[k])
    margin = scores.get(NONE_OPTION_ID, 0.0) - scores[best_type]
    # „żaden” musi wyraźnie wygrać: na danych pozytywy mają przewagę „żadnego” najwyżej 0.16,
    # a negatywy co najmniej 0.56 (eval/classify_eval.py, Basal)
    return (None if margin > none_margin else best_type), best_type, margin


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
    type_id, best_type, margin = _decide(scores, cfg.decision.none_margin)
    reasons = _uncertainty(text, opts, decision, method, type_id, margin, cfg)
    if type_id is None:
        p_none = scores.get(NONE_OPTION_ID, 0.0)
        rationale = f"najbliżej: {best_type}, p={scores[best_type]:.2f}"
        return Classification(None, p_none, scores, method, rationale, reasons)
    return Classification(type_id, scores[type_id], scores, method, None, reasons)


def _uncertainty(
    text: str,
    opts: list[Option],
    decision: DecisionClient,
    method: str,
    type_id: str | None,
    margin: float,
    cfg: AppConfig,
) -> tuple[str, ...]:
    """Powody, dla których decyzja o typie jest niepewna (pusta krotka: pewna)."""
    u = cfg.decision.uncertain
    if not u.enabled:
        return ()
    if method == KEYWORDS:
        return ("decydowały słowa kluczowe, nie model decyzyjny",)
    reasons = []
    if type_id is not None and margin > u.none_margin_from:
        reasons.append(f"„żaden z powyższych” blisko wygranej (p(żaden) − p(typ) = {margin:+.2f})")
    n = u.second_view_chars
    if n is not None and len(text) > n:
        try:
            second, _, _ = _decide(
                decision.choose(text[:n], QUESTION, opts), cfg.decision.none_margin
            )
        except DecisionUnavailable as exc:
            log.warning("drugi widok niedostępny (%s)", exc)
            reasons.append("drugi widok niedostępny (model decyzyjny nie odpowiedział)")
        else:
            if second != type_id:
                reasons.append(f"początek dokumentu wskazuje: {second or 'żaden z powyższych'}")
    return tuple(reasons)
