"""Krok 4 pipeline'u: wybór wartości spośród kandydatów (README 5). Własność: WP6.

Kandydaci są już znormalizowani i sprawdzeni (``extract``). Tu wybieramy jednego na pole:
pierwszy poprawny w kolejności metod z configu (``methods`` pola; bez nich ``regex`` przed
``llm``), potem ``differs_from`` i ``null_unless``. Odrzuceni kandydaci trafiają do śladu.
"""

from __future__ import annotations

import dataclasses
import re

from ..models import Candidate, Document, FieldResult
from ..registry import DocType, FieldSpec

METHOD_ORDER = {"regex": 0, "llm": 1, "choice": 2, "derived": 3}


def pattern_of(path: str) -> str:
    """``a[0].b`` → ``a[].b``."""
    return re.sub(r"\[\d+\]", "[]", path)


def _list_sizes(paths: list[str]) -> dict[str, int]:
    """Liczba elementów każdej listy, np. ``{"a[]": 2}``, z konkretnych ścieżek pól."""
    sizes: dict[str, int] = {}
    for p in paths:
        for m in re.finditer(r"\[(\d+)\]", p):
            prefix = pattern_of(p[: m.start()]) + "[]"
            sizes[prefix] = max(sizes.get(prefix, 0), int(m.group(1)) + 1)
    return sizes


def resolve(
    candidates: dict[str, list[Candidate]], doctype: DocType, doc: Document
) -> list[FieldResult]:
    specs: dict[str, FieldSpec] = {f.path: f for f in doctype.fields}
    results: list[FieldResult] = []
    # rozmiar listy wyznaczają wartości z tekstu, nie pola wyliczane (jak w assemble)
    anchored = [
        p
        for p, cands in candidates.items()
        if any(c.valid and c.value is not None and c.method != "derived" for c in cands)
    ]
    sizes = _list_sizes(anchored)
    picked: dict[str, tuple[Candidate | None, list[Candidate]]] = {}
    for path in sorted(candidates, key=lambda p: (pattern_of(p), p)):
        spec = specs[pattern_of(path)]
        cands = sorted(candidates[path], key=lambda c: _rank(spec, c.method))
        picked[path] = (_first(spec, cands), cands)
    for path, (chosen, cands) in list(picked.items()):
        spec = specs[pattern_of(path)]
        if chosen is None or spec.differs_from is None:
            continue
        target = same_instance(path, spec.differs_from)
        if "[]" in target:  # inna lista: wartość nie może się równać żadnemu jej elementowi
            others = {
                c.value
                for p, (c, _) in picked.items()
                if c is not None and c.value is not None and pattern_of(p) == pattern_of(target)
            }
        else:
            other = picked.get(target, (None, []))[0]
            others = {other.value} if other is not None and other.value is not None else set()
        if not others:
            continue
        note = f"równa polu {spec.differs_from}"
        cands = [
            dataclasses.replace(c, valid=False, notes=(*c.notes, note))
            if c.valid and c.value in others
            else c
            for c in cands
        ]
        picked[path] = (_first(spec, cands), cands)
    for path, (chosen, cands) in picked.items():
        rule = specs[pattern_of(path)].null_unless
        if chosen is not None and rule is not None and not _holds(rule, path, sizes, picked):
            chosen = None
        rejected = tuple(c for c in cands if c is not chosen)
        results.append(FieldResult(path, chosen.value if chosen else None, chosen, rejected))
    return results


def _rank(spec: FieldSpec, method: str) -> int:
    """Pozycja metody w ``methods`` pola; metody spoza listy po nich, w ``METHOD_ORDER``."""
    kinds = [m.kind for m in spec.methods]
    if method in kinds:
        return kinds.index(method)
    return len(kinds) + METHOD_ORDER.get(method, 9)


def _first(spec: FieldSpec, cands: list[Candidate]) -> Candidate | None:
    chosen = next((c for c in cands if c.valid and c.value is not None), None)
    if chosen is not None and spec.compare == "long_string":
        chosen = _fullest(chosen, cands)
    return chosen


def _fold(value: object) -> str:
    return " ".join(str(value).split()).lower()


def _fullest(chosen: Candidate, cands: list[Candidate]) -> Candidate:
    """Przy długim tekście wygrywa pełniejsza wersja tej samej wartości (np. tytuł ucięty
    przez regex na końcu linii a pełny z LLM). Inne wartości nie zmieniają wyboru."""
    best = chosen
    for c in cands:
        usable = c.valid and c.value is not None
        if (
            usable
            and _fold(best.value) in _fold(c.value)
            and len(str(c.value)) > len(str(best.value))
        ):
            best = c
    return best


def _holds(rule, path: str, sizes: dict[str, int], picked) -> bool:
    if rule.min_items is not None:
        return sizes.get(rule.min_items.list_, 0) >= rule.min_items.n
    other = same_instance(path, rule.equals.field)
    chosen = picked.get(other, (None, []))[0]
    return chosen is not None and chosen.value == rule.equals.value


def same_instance(concrete: str, pattern: str) -> str:
    """Ścieżka ``pattern`` z indeksami list wziętymi z ``concrete`` (ta sama instancja)."""
    out = pattern
    for m in re.finditer(r"([^.\[\]]+)\[(\d+)\]", concrete):
        out = out.replace(f"{m.group(1)}[]", f"{m.group(1)}[{m.group(2)}]", 1)
    return out
