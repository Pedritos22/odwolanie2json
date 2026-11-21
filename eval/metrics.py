"""Metryki ewaluacji (README 8.3). Własność: WP7.

Spłaszczamy JSON do liści. Elementy list parujemy tak, by zgadzało się jak najwięcej liści,
niezależnie od kolejności. Porównanie główne jest ścisłe: ta sama wartość i typ JSON.
Dodatkowo F1 „UZP-like”: pola „długi string” porównywane po podobieństwie tekstu.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

LONG_STRING_THRESHOLD = 0.9


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            out |= flatten(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            out |= flatten(v, f"{prefix}[{i}]")
    else:
        out[prefix] = data
    return out


def pattern(path: str) -> str:
    return re.sub(r"\[\d+\]", "[]", path)


def equal(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def similar(a: Any, b: Any) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return equal(a, b)
    fa, fb = " ".join(a.split()).lower(), " ".join(b.split()).lower()
    return SequenceMatcher(None, fa, fb).ratio() >= LONG_STRING_THRESHOLD


def _score(pred: Any, ref: Any) -> int:
    pf, rf = flatten(pred), flatten(ref)
    return sum(1 for k, v in rf.items() if v is not None and equal(pf.get(k), v))


def align(pred: Any, ref: Any) -> Any:
    """Przestawia elementy list w ``pred`` tak, by najlepiej pasowały do ``ref``."""
    if isinstance(pred, dict) and isinstance(ref, dict):
        return {k: align(v, ref.get(k)) for k, v in pred.items()}
    if isinstance(pred, list) and isinstance(ref, list):
        items = [align(p, ref[i] if i < len(ref) else None) for i, p in enumerate(pred)]
        if len(items) > 7:
            return items
        best, best_score = items, -1
        for perm in itertools.permutations(range(len(items))):
            cand = [items[i] for i in perm]
            score = sum(_score(c, r) for c, r in zip(cand, ref, strict=False))
            if score > best_score:
                best, best_score = cand, score
        return [align(c, ref[i] if i < len(ref) else None) for i, c in enumerate(best)]
    return pred


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def f1(self) -> float:
        d = 2 * self.tp + self.fp + self.fn
        return 1.0 if d == 0 else 2 * self.tp / d

    def precision(self) -> float:
        return 1.0 if self.tp + self.fp == 0 else self.tp / (self.tp + self.fp)

    def recall(self) -> float:
        return 1.0 if self.tp + self.fn == 0 else self.tp / (self.tp + self.fn)


@dataclass
class Score:
    strict: Counts = field(default_factory=Counts)
    uzp: Counts = field(default_factory=Counts)
    per_field: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    errors: list[tuple[str, str, Any, Any]] = field(default_factory=list)


def compare(pred: Any, ref: Any | None, long_fields: set[str], score: Score, doc: str) -> None:
    """Dodaje liczniki dla jednego dokumentu. ``ref is None`` oznacza negatyw (oczekiwane ``{}``)."""
    pred_flat = flatten(align(pred, ref) if ref is not None else pred) if pred else {}
    ref_flat = flatten(ref) if ref is not None else {}
    for key in sorted(set(pred_flat) | set(ref_flat)):
        p, r = pred_flat.get(key), ref_flat.get(key)
        pat = pattern(key)
        for counts, same in (
            (score.strict, equal),
            (score.uzp, similar if pat in long_fields else equal),
        ):
            if p is not None and r is not None and same(p, r):
                counts.tp += 1
            else:
                if p is not None:
                    counts.fp += 1
                if r is not None:
                    counts.fn += 1
        fc = score.per_field[pat]
        if p is not None and r is not None and equal(p, r):
            fc.tp += 1
        else:
            fc.fp += p is not None
            fc.fn += r is not None
            if p is not None or r is not None:
                score.errors.append((doc, key, p, r))
