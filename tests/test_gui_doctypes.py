"""GUI (WP9): nowe typy dokumentów z formularza zapisywane jako YAML w config/. Bez modeli przez API."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from odwolania2json.gui.doctypes import GUI_MARK, slug
from odwolania2json.registry import load

from .pdf_factory import text_pdf
from .test_gui_settings import gui, upload  # noqa: F401  (fixture)

KONTRA = {
    "name": "Kontrodwołanie",
    "description": "Pismo, w którym strona odpowiada na wniesione odwołanie.",
    "not_this": "Odwołanie wykonawcy, pełnomocnictwo, przelew.",
    "keywords": "kontrodwolanie, oddalenie odwolania",
    "page_from": "1",
    "page_to": "",
    "fields": [
        {"path": "Kontrodwolanie.data", "type": "date", "description": "data pisma"},
        {"path": "Kontrodwolanie.autor", "type": "org_name", "description": "kto wnosi pismo"},
    ],
}


def type_file(store, tid):
    return store.settings.base_registry.config_dir / "document_types" / f"{tid}.yaml"


def test_slug():
    assert slug("Kontrodwołanie") == "kontrodwolanie"
    assert slug("Pismo ŻÓŁTE (wersja 2)") == "pismo_zolte_wersja_2"
    assert slug("2 pismo") == "typ_2_pismo"


def test_add_type_writes_yaml_and_activates_it(gui):  # noqa: F811
    client, store, decision, _ = gui
    res = client.post("/api/types", json=KONTRA)
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["created"] == "kontrodwolanie"
    added = next(t for t in data["types"] if t["id"] == "kontrodwolanie")
    assert added["custom"] and added["enabled"] and added["name"] == "Kontrodwołanie"
    assert {"id": "date", "label": "data"} in data["field_types"]

    path = type_file(store, "kontrodwolanie")
    assert path.read_text("utf-8").splitlines()[0] == GUI_MARK
    _, reg = load(store.settings.base_registry.config_dir)  # ten sam plik działa w CLI
    dt = reg.types["kontrodwolanie"]
    assert [f.path for f in dt.fields] == ["Kontrodwolanie.data", "Kontrodwolanie.autor"]
    assert dt.spec.text.pages == (1, None)
    assert dt.classification.keywords == ("kontrodwolanie", "oddalenie odwolania")

    # typy z configu nie są oznaczone jako usuwalne
    assert not any(t["custom"] for t in data["types"] if t["id"] != "kontrodwolanie")
    # nowy typ trafia do modelu decyzyjnego przy następnym pliku
    assert "kontrodwolanie" in store.registry.types
    upload(client, "pismo.pdf", text_pdf(["Kontrodwolanie: wnosimy o oddalenie odwolania."]))
    store.drain()
    assert "kontrodwolanie" in {o.id for o in decision.seen[-1]}
    entry = client.get("/api/files").json()[0]
    assert entry["classification"]["type"] == "kontrodwolanie", entry


@pytest.mark.parametrize(
    "change, msg",
    [
        ({"name": ""}, "nazwa typu"),
        ({"id": "Zle-ID"}, "identyfikator"),
        ({"description": "  "}, "opis typu"),
        ({"fields": []}, "co najmniej jedno pole"),
        ({"fields": [{"path": "a..b", "type": "string", "description": "x"}]}, "ścieżka"),
        ({"fields": [{"path": "a", "type": "enum", "description": "x"}]}, "typ wartości"),
        ({"fields": [{"path": "a", "type": "string", "description": ""}]}, "opis"),
        ({"page_from": "3", "page_to": "2"}, "strona do"),
    ],
)
def test_invalid_type_is_rejected_without_file(gui, change, msg):  # noqa: F811
    client, store, _, _ = gui
    before = sorted(p.name for p in type_file(store, "x").parent.iterdir())
    res = client.post("/api/types", json={**KONTRA, **change})
    assert res.status_code == 422 and msg in res.json()["detail"], res.text
    assert sorted(p.name for p in type_file(store, "x").parent.iterdir()) == before


def test_registry_errors_roll_back(gui):  # noqa: F811
    client, store, _, _ = gui
    # ścieżka liścia i ścieżka kontenera jednocześnie: odrzuca dopiero registry.load
    fields = [
        {"path": "a", "type": "string", "description": "x"},
        {"path": "a.b", "type": "string", "description": "y"},
    ]
    res = client.post("/api/types", json={**KONTRA, "fields": fields})
    assert res.status_code == 422, res.text
    assert not type_file(store, "kontrodwolanie").exists()
    assert "kontrodwolanie" not in store.registry.types


def test_duplicate_id_rejected(gui):  # noqa: F811
    client, store, _, _ = gui
    existing = next(iter(store.registry.types))
    res = client.post("/api/types", json={**KONTRA, "id": existing})
    assert res.status_code == 422 and "już istnieje" in res.json()["detail"]
    assert client.post("/api/types", json=KONTRA).status_code == 201
    assert client.post("/api/types", json=KONTRA).status_code == 422


def test_delete_only_gui_types(gui):  # noqa: F811
    client, store, _, _ = gui
    existing = next(iter(store.registry.types))
    res = client.delete(f"/api/types/{existing}")
    assert res.status_code == 422 and type_file(store, existing).exists()
    assert client.delete("/api/types/nie_ma").status_code == 404

    client.post("/api/types", json=KONTRA)
    res = client.delete("/api/types/kontrodwolanie")
    assert res.status_code == 200, res.text
    assert not type_file(store, "kontrodwolanie").exists()
    assert "kontrodwolanie" not in store.registry.types
    assert all(t["id"] != "kontrodwolanie" for t in res.json()["types"])


def test_settings_survive_new_type(gui):  # noqa: F811
    client, _, _, _ = gui
    s = client.get("/api/settings").json()
    first = s["types"][0]
    first["prompt"] = "Własny prompt."
    assert client.put("/api/settings", json=s).status_code == 200
    data = client.post("/api/types", json=KONTRA).json()
    kept = next(t for t in data["types"] if t["id"] == first["id"])
    assert kept["prompt"] == "Własny prompt."
