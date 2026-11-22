"""Drzewo pól typu dokumentu i schemat JSON odpowiedzi LLM (README 6). Własność: WP3.

Schemat i opis pól powstają wyłącznie z configu: nowy typ albo nowe pole w YAML od razu
trafia do promptu, bez zmian w kodzie. Pole bez metod oznacza „wyciągnij przez LLM”.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..registry import DocType, FieldSpec, Registry, parse_path

JSON_TYPES = {
    "int": "integer",
    "amount": "number",
}


@dataclass
class Node:
    """Węzeł drzewa pól: obiekt, lista obiektów albo liść z ``FieldSpec``."""

    key: str
    path: str  # ścieżka wzorcowa, np. "a[].b"
    is_list: bool = False
    spec: FieldSpec | None = None
    children: dict[str, Node] = field(default_factory=dict)


def build_tree(fields: tuple[FieldSpec, ...]) -> Node:
    root = Node("", "")
    for f in fields:
        node = root
        acc: list[str] = []
        for part in parse_path(f.path):
            acc.append(part.key + ("[]" if part.is_list else ""))
            node = node.children.setdefault(
                part.key, Node(part.key, ".".join(acc), is_list=part.is_list)
            )
        node.spec = f
    return root


def llm_kind(f: FieldSpec) -> bool:
    """Pole idzie do LLM, gdy ma metodę ``llm`` albo nie ma żadnych metod."""
    if not f.methods:
        return True
    return any(m.kind == "llm" for m in f.methods)


def _leaf_schema(f: FieldSpec, registry: Registry) -> dict[str, Any]:
    if f.dictionary:
        keys = list(registry.dictionaries[f.dictionary].keys())
        return {"enum": [*keys, None]}
    if f.options:
        return {"enum": [*f.options.keys(), None]}
    return {"type": [JSON_TYPES.get(f.type, "string"), "null"]}


def llm_schema(dt: DocType, registry: Registry) -> dict[str, Any] | None:
    """Schemat JSON dla pól LLM albo ``None``, gdy typ nie ma takich pól."""

    def walk(node: Node) -> dict[str, Any] | None:
        if node.spec is not None:
            return _leaf_schema(node.spec, registry) if llm_kind(node.spec) else None
        props = {k: s for k, child in node.children.items() if (s := walk(child)) is not None}
        if not props:
            return None
        obj = {"type": "object", "properties": props, "required": list(props)}
        if node.is_list:
            return {"type": "array", "items": obj}
        return obj

    return walk(build_tree(dt.fields))


# typy, które różnią się tylko normalizacją po odpowiedzi LLM: w prompcie zwykły napis (LLM nic z nich
# nie ma, a zmiana promptu unieważnia cache odpowiedzi dla każdego dokumentu typu)
PROMPT_TYPE = {"case_number": "string"}


def field_guide(dt: DocType, registry: Registry) -> str:
    """Opis pól dla promptu: ścieżka, typ, opis z YAML, opcje i słowniki."""
    lines = []
    for prefix, spec in dt.spec.lists.items():
        if spec.description:
            lines.append(f"- {prefix} (lista): {spec.description}")
    for f in dt.fields:
        if not llm_kind(f):
            continue
        desc = " ".join((f.description or "").split())
        lines.append(f"- {f.path} [{PROMPT_TYPE.get(f.type, f.type)}]: {desc}")
        if f.options:
            lines.extend(f"    {k} = {v}" for k, v in f.options.items())
        if f.dictionary:
            for e in registry.dictionaries[f.dictionary].spec.entries:
                lines.append(
                    f"    {e.key} = {e.value}" + (f" ({e.description})" if e.description else "")
                )
    return "\n".join(lines)
