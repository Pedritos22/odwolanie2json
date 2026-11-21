"""Krok 5 pipeline'u: JSON w kolejności kluczy ze schematu typu (README 4.2). Własność: WP0.

Zawsze pełna struktura: brakujące wartości to ``null``. Liczbę elementów listy wyznaczają
znalezione wartości, z ograniczeniami ``min_items`` i ``max_items`` z configu. Element listy,
w którym nic nie znaleziono, odpada, chyba że lista miałaby wtedy mniej niż ``min_items``.
"""

from __future__ import annotations

import re
from typing import Any

from .extract.schema import Node, build_tree
from .models import FieldResult
from .registry import DocType


def build(doctype: DocType, fields: list[FieldResult]) -> dict[str, Any]:
    values = {r.path: r.value for r in fields}
    # element listy istnieje, gdy ma wartość z tekstu; pola wyliczane go nie tworzą
    anchors = {
        r.path
        for r in fields
        if r.value is not None and r.chosen is not None and r.chosen.method != "derived"
    }
    return _object(build_tree(doctype.fields), "", values, doctype, anchors)


def _object(
    node: Node, prefix: str, values: dict[str, Any], dt: DocType, anchors: set[str]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, child in node.children.items():
        path = f"{prefix}.{key}" if prefix else key
        if child.spec is not None:
            out[key] = values.get(path)
        elif child.is_list:
            out[key] = _list(child, path, values, dt, anchors)
        else:
            out[key] = _object(child, path, values, dt, anchors)
    return out


def _list(
    node: Node, path: str, values: dict[str, Any], dt: DocType, anchors: set[str]
) -> list[Any]:
    spec = dt.spec.lists.get(node.path)
    min_items = spec.min_items if spec else 1
    max_items = spec.max_items if spec else None
    rx = re.compile(re.escape(path) + r"\[(\d+)\]")
    found = sorted({int(m.group(1)) for p in anchors if (m := rx.match(p))})
    if max_items is not None:
        found = found[:max_items]
    items = [_object(node, f"{path}[{i}]", values, dt, anchors) for i in found]
    while len(items) < min_items:
        items.append(_object(node, f"{path}[{len(items) + 10_000}]", {}, dt, set()))
    return items
