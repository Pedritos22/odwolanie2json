"""Config ↔ dane organizatora: kolejność kluczy i struktura JSON (README 4.2, F11 w planie).

Mapowanie typ → plik referencyjny jest tylko tutaj (testy mogą znać nazwy typów, src/ nie).
"""

import json
from typing import Any

import pytest

from odwolania2json.registry import json_schemas, load

from .conftest import CONFIG_DIR

REFERENCE_FILE = {
    "odwolanie": "odwolanie.json",
    "pelnomocnictwo": "pelnomocnictwo.json",
    "przelew": "przelew.json",  # w dane/ nazwa JSON-a różni się od PDF-a (README 3.1)
}


def shape(value: Any) -> Any:
    """Struktura bez wartości: klucze w kolejności, listy porównywane po elementach."""
    if isinstance(value, dict):
        return [(k, shape(v)) for k, v in value.items()]
    if isinstance(value, list):
        return ["list", sorted({json.dumps(shape(v)) for v in value})]
    return "leaf"


def test_reference_mapping_covers_config():
    _, reg = load(CONFIG_DIR)
    assert set(reg.types) == set(REFERENCE_FILE)


def test_real_config_loads():
    app, reg = load(CONFIG_DIR)
    assert app.negative_output == "empty_object"
    assert len(reg.types) == 3
    d = next(iter(reg.dictionaries.values()))
    assert len(d.keys()) == 12
    assert "/" in d.value(6)  # README 3.5: zapis z „/” (UZP, 2026-11-21)


@pytest.mark.parametrize("type_id", sorted(REFERENCE_FILE))
def test_skeleton_matches_every_reference_json(organizer_data, type_id):
    _, reg = load(CONFIG_DIR)
    expected = shape(reg.types[type_id].skeleton())
    refs = sorted((organizer_data / "dane").glob(f"przyklad_*/{REFERENCE_FILE[type_id]}"))
    assert len(refs) == 60
    mismatched = [
        p.parent.name for p in refs if shape(json.loads(p.read_text("utf-8"))) != expected
    ]
    assert not mismatched, f"struktura różna od configu: {mismatched}"


def test_committed_json_schemas_are_fresh():
    for name, schema in json_schemas().items():
        path = CONFIG_DIR / "schema" / f"{name}.schema.json"
        assert path.exists(), (
            f"brak {path}; uruchom python -m odwolania2json.registry --write-schema"
        )
        on_disk = json.loads(path.read_text("utf-8"))
        assert on_disk == schema, f"{path.name} nieaktualny; uruchom --write-schema"
