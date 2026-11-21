"""Segmenty tekstu z configu (README 6.2). Własność: WP3.

Segment to blok tekstu wyznaczony etykietami, nie pozycją w szablonie (Z3): zaczyna się
trafieniem ``start`` i kończy pierwszym trafieniem któregoś z ``end`` (albo końcem okna).
``within`` zawęża szukanie do innego segmentu, ``multiple`` bierze wszystkie wystąpienia,
a ``split`` dzieli segment na elementy listy (tekst przed pierwszym podziałem odpada).
``fallback: parent`` daje cały segment nadrzędny, gdy ``start`` nic nie trafił.
``pages`` nie jest jeszcze obsługiwane: segment widzi tekst typu (``text.pages``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ..registry import SegmentSpec, expand_macros

Span = tuple[int, int]


def find_segments(
    segments: Mapping[str, SegmentSpec], text: str, macros: Mapping[str, str]
) -> dict[str, list[Span]]:
    """Zakresy (początek, koniec) każdego segmentu w ``text``; pusta lista, gdy brak trafienia."""

    def compile_(pattern: str) -> re.Pattern[str]:
        return re.compile(expand_macros(pattern, macros), re.MULTILINE)

    out: dict[str, list[Span]] = {}

    def resolve(sid: str) -> list[Span]:
        if sid in out:
            return out[sid]
        spec = segments[sid]
        windows = [(0, len(text))] if spec.within is None else resolve(spec.within)
        start = compile_(spec.start)
        ends = [compile_(p) for p in _as_tuple(spec.end)]
        spans: list[Span] = []
        for ws, we in windows:
            found = _occurrences(text, ws, we, start, ends, spec.multiple)
            if not found and spec.fallback == "parent" and spec.within is not None:
                found = [(ws, we)]
            spans.extend(found)
        if spec.split:
            spans = [part for span in spans for part in _split(text, span, compile_(spec.split))]
        out[sid] = spans
        return spans

    for sid in segments:
        resolve(sid)
    return out


def _as_tuple(end: str | tuple[str, ...] | None) -> tuple[str, ...]:
    if end is None:
        return ()
    return (end,) if isinstance(end, str) else end


def _occurrences(
    text: str, ws: int, we: int, start: re.Pattern[str], ends: list[re.Pattern[str]], multiple: bool
) -> list[Span]:
    spans: list[Span] = []
    pos = ws
    while pos < we and (m := start.search(text, pos, we)):
        stops = [e.start() for p in ends if (e := p.search(text, m.end(), we))]
        stop = min(stops, default=we)
        spans.append((m.start(), stop))
        if not multiple:
            break
        pos = max(stop, m.end() + 1)
    return spans


def _split(text: str, span: Span, pattern: re.Pattern[str]) -> list[Span]:
    s, e = span
    cuts = [m.start() for m in pattern.finditer(text, s, e)]
    if not cuts:
        return [span]
    return [(a, b) for a, b in zip(cuts, [*cuts[1:], e], strict=True) if b > a]
