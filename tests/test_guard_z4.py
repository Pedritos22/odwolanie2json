"""Strażnik Z4: w src/ nie ma nazw typów dokumentów ani pól (README 6, 10).

Sprawdzamy literały napisów (ast) względem kluczy JSON, id typów, segmentów i słowników
z configu. Nazwy wbudowanych typów wartości (np. ``nip``) są dozwolone: to kod generyczny.
Id typów dokumentów szukamy dodatkowo jako podciągu w całym kodzie (także w komentarzach).
"""

import ast
from pathlib import Path

from odwolania2json.registry import VALUE_TYPES, load, parse_path

from .conftest import CONFIG_DIR, REPO_ROOT

SRC = REPO_ROOT / "src"


def domain_names() -> tuple[set[str], set[str]]:
    _, reg = load(CONFIG_DIR)
    type_ids = set(reg.types)
    names = set(type_ids) | set(reg.dictionaries)
    for dt in reg.types.values():
        names |= set(dt.spec.segments)
        for f in dt.fields:
            names |= {part.key for part in parse_path(f.path)}
    return type_ids, names - VALUE_TYPES


def python_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def test_no_domain_string_literals_in_src():
    _, names = domain_names()
    lowered = {n.lower() for n in names}
    hits = []
    for path in python_files():
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            is_str = isinstance(node, ast.Constant) and isinstance(node.value, str)
            if is_str and node.value.lower() in lowered:
                hits.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}: {node.value!r}")
    assert not hits, "nazwy pól/typów w src/ (Z4):\n" + "\n".join(hits)


def test_no_document_type_ids_anywhere_in_src():
    type_ids, _ = domain_names()
    hits = []
    for path in python_files():
        for lineno, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            low = line.lower()
            hits += [f"{path.relative_to(REPO_ROOT)}:{lineno}: {t}" for t in type_ids if t in low]
    assert not hits, "id typów dokumentów w src/ (Z4):\n" + "\n".join(hits)


def test_guard_sees_the_config():
    type_ids, names = domain_names()
    assert type_ids and len(names) > len(type_ids)
