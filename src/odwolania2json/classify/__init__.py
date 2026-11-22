"""Krok 2 pipeline'u: typ dokumentu albo „nie udało się dopasować typu” (README 5). Własność: WP2.

Wersja minimalna do pierwszego przebiegu end-to-end (do uzgodnienia z WP2): opcje to typy
z rejestru (opis i ``not_this`` z YAML) plus „żaden z powyższych”. Decyzję podejmuje
``DecisionClient`` z configu. Przy awarii API przechodzimy na słowa kluczowe. Nazwa pliku
nigdy nie jest cechą (Z1).

Niepewność (``decision.uncertain``, README 4.3): typ jest oznaczany jako niepewny, gdy
„żaden” jest blisko wygranej, gdy sam początek dokumentu daje inną decyzję (drugi widok)
albo gdy decydowały słowa kluczowe zamiast modelu decyzyjnego.

Reguły typu z configu (``classification.require_any``, ``reject_if``, README 6.2) wykluczają
typ, gdy tekst nie ma dowodu typu albo ma cechę innego dokumentu (np. nagłówek orzeczenia KIO).
``accept_if`` (wszystkie wzorce naraz) wybiera typ bez względu na próg modelu.
Prawdopodobieństwo wykluczonego typu wynosi 0, a pozostałe są przeskalowane, więc jego masa
nie przechodzi na inny typ, tylko w proporcji na wszystkie pozostałe opcje.
"""

from __future__ import annotations

import logging
import re

from ..llm.decision import KeywordDecisionClient
from ..models import (
    NONE_OPTION_ID,
    Classification,
    DecisionClient,
    DecisionUnavailable,
    Document,
    Option,
)
from ..registry import AppConfig, Registry, expand_macros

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


def excluded_types(text: str, registry: Registry) -> dict[str, str]:
    """Typy wykluczone regułami z configu, z powodem (``require_any``, ``reject_if``)."""

    def hit(patterns: tuple[str, ...]) -> bool:
        return any(
            re.search(expand_macros(p, registry.macros), text, re.MULTILINE) for p in patterns
        )

    out: dict[str, str] = {}
    for dt in registry.types.values():
        c = dt.classification
        if c.require_any and not hit(c.require_any):
            out[dt.id] = "brak cech typu (require_any)"
        elif c.reject_if and hit(c.reject_if):
            out[dt.id] = "cecha innego dokumentu (reject_if)"
    return out


def accepted_type(text: str, registry: Registry, excluded: dict[str, str]) -> str | None:
    """Jedyny typ, którego ``accept_if`` trafia w całości (i nie jest wykluczony), albo ``None``."""
    hits = [
        dt.id
        for dt in registry.types.values()
        if dt.classification.accept_if
        and dt.id not in excluded
        and all(
            re.search(expand_macros(p, registry.macros), text, re.MULTILINE)
            for p in dt.classification.accept_if
        )
    ]
    return hits[0] if len(hits) == 1 else None


def apply_exclusions(scores: dict[str, float], excluded: dict[str, str]) -> dict[str, float]:
    """Zeruje wykluczone typy i przeskalowuje resztę do sumy 1."""
    if not excluded:
        return scores
    kept = {k: 0.0 if k in excluded else v for k, v in scores.items()}
    total = sum(kept.values())
    if total <= 0:
        return {k: 1.0 if k == NONE_OPTION_ID else 0.0 for k in scores}
    return {k: v / total for k, v in kept.items()}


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
    excluded = excluded_types(text, registry)
    scores = apply_exclusions(scores, excluded)
    type_id, best_type, margin = _decide(scores, cfg.decision.none_margin)
    if (forced := accepted_type(text, registry, excluded)) is not None:
        # mocny dowód z configu (np. tytuł „PEŁNOMOCNICTWO” i „udzielam … pełnomocnictwa”)
        return Classification(forced, scores.get(forced, 0.0), scores, method, None, ())
    reasons = _uncertainty(text, opts, decision, method, type_id, margin, cfg, excluded)
    if type_id is None:
        p_none = scores.get(NONE_OPTION_ID, 0.0)
        rationale = f"najbliżej: {best_type}, p={scores[best_type]:.2f}"
        if excluded:
            rationale += "; wykluczone: " + ", ".join(f"{t} ({r})" for t, r in excluded.items())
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
    excluded: dict[str, str] | None = None,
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
                apply_exclusions(decision.choose(text[:n], QUESTION, opts), excluded or {}),
                cfg.decision.none_margin,
            )
        except DecisionUnavailable as exc:
            log.warning("drugi widok niedostępny (%s)", exc)
            reasons.append("drugi widok niedostępny (model decyzyjny nie odpowiedział)")
        else:
            if second != type_id:
                reasons.append(f"początek dokumentu wskazuje: {second or 'żaden z powyższych'}")
    return tuple(reasons)
