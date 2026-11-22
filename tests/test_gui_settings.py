"""GUI (WP9): ustawienia typów i promptów, oznaczanie sprawdzonych, foldery. Bez modeli przez API."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from odwolania2json.classify import options
from odwolania2json.gui.app import create_app, run_info
from odwolania2json.gui.settings import default_prompt
from odwolania2json.gui.store import FileStore
from odwolania2json.llm.decision import KeywordDecisionClient
from odwolania2json.models import NONE_OPTION_ID, Clients
from odwolania2json.registry import load

from .pdf_factory import text_pdf
from .test_pipeline import TEXT, setup


class RecordingDecision(KeywordDecisionClient):
    """Słowa kluczowe, ale zapamiętuje opcje, które dostał model decyzyjny."""

    def __init__(self) -> None:
        super().__init__(none_weight=0.5)
        self.seen: list = []

    def choose(self, text, question, opts):
        self.seen.append(list(opts))
        return super().choose(text, question, opts)


@pytest.fixture
def gui(tmp_path):
    app_cfg, reg, clients, _, _, _ = setup(tmp_path, {"dokument": {"numer": "17"}, "osoby": []})
    decision = RecordingDecision()
    clients = Clients(decision=decision, llm=clients.llm)
    store = FileStore(tmp_path / "gui", app_cfg, reg, clients, None)
    client = TestClient(create_app(store, info=run_info(store, use_api=False)))
    return client, store, decision, (app_cfg, reg)


def upload(client, name: str, data: bytes) -> dict:
    res = client.post("/api/files", params={"name": name}, content=data)
    assert res.status_code == 201, res.text
    return res.json()


def test_defaults_match_config_exactly(gui):
    client, store, _, (cfg, reg) = gui
    s = client.get("/api/settings").json()
    assert [t["id"] for t in s["types"]] == list(reg.types)
    for t in s["types"]:
        dt = reg.types[t["id"]]
        assert t["enabled"] and t["label"] == dt.label
        assert t["prompt"] == t["default_prompt"] == default_prompt(dt)
    # bez zmian GUI klasyfikuje dokładnie tymi samymi opcjami co CLI
    assert options(store.registry, store.cfg) == options(reg, cfg)
    assert all(store.registry.types[k] is reg.types[k] for k in reg.types)
    assert s["none"]["id"] == NONE_OPTION_ID and s["saved"] is False


def test_custom_prompt_reaches_decision_model_and_persists(gui, tmp_path):
    client, store, decision, (cfg, reg) = gui
    tid = next(iter(reg.types))
    body = {
        "types": [
            {"id": tid, "enabled": True, "label": "Mój typ", "prompt": "  Prompt od zera.  "}
        ],
        "none_prompt": "Coś zupełnie innego.",
    }
    res = client.put("/api/settings", json=body)
    assert res.status_code == 200, res.text
    assert res.json()["types"][0]["prompt"] == "Prompt od zera."

    upload(client, "a.pdf", text_pdf(["\n".join(TEXT)]))
    store.drain()
    opts = {o.id: o for o in decision.seen[0]}
    assert opts[tid].label == "Mój typ" and opts[tid].description == "Prompt od zera."
    assert opts[NONE_OPTION_ID].description == "Coś zupełnie innego."
    assert reg.types[tid].label != "Mój typ"  # rejestr z configu nietknięty

    saved = json.loads((tmp_path / "gui" / "settings.json").read_text("utf-8"))
    assert saved["types"][tid]["label"] == "Mój typ"
    again = FileStore(tmp_path / "gui", cfg, reg, store.clients, None)  # restart serwera
    assert again.registry.types[tid].label == "Mój typ"

    reset = client.delete("/api/settings").json()
    assert reset["types"][0]["label"] == reg.types[tid].label and reset["saved"] is False
    assert store.registry.types[tid] is reg.types[tid]


def test_settings_validation(gui):
    client, _, _, (_, reg) = gui
    tid = next(iter(reg.types))
    off = client.put("/api/settings", json={"types": [{"id": tid, "enabled": False}]})
    assert off.status_code == 422 and "co najmniej jeden" in off.json()["detail"]
    empty = client.put("/api/settings", json={"types": [{"id": tid, "prompt": " "}]})
    assert empty.status_code == 422 and "promptu" in empty.json()["detail"]
    unknown = client.put("/api/settings", json={"types": [{"id": "nie_ma", "enabled": False}]})
    assert unknown.status_code == 200  # nieznane typy pomijamy


def test_disabled_type_is_not_offered(tmp_path):
    _, reg, _, _, _, _ = setup(tmp_path, {"dokument": {"numer": "17"}, "osoby": []})
    # drugi typ w configu: kopia pierwszego pod innym id
    cfg_dir = tmp_path / "config"
    first = next(iter(reg.types.values()))
    second = (cfg_dir / "document_types" / first.source.name).read_text("utf-8")
    second = second.replace(f"id: {first.id}", "id: drugi_typ", 1)
    (cfg_dir / "document_types" / "drugi_typ.yaml").write_text(second, "utf-8")
    app_cfg2, reg2 = load(cfg_dir)
    assert "drugi_typ" in reg2.types
    decision = RecordingDecision()
    store = FileStore(tmp_path / "gui2", app_cfg2, reg2, Clients(decision=decision), None)
    client = TestClient(create_app(store))
    res = client.put("/api/settings", json={"types": [{"id": "drugi_typ", "enabled": False}]})
    assert res.status_code == 200, res.text
    assert list(store.registry.types) == [first.id]
    upload(client, "a.pdf", text_pdf(["\n".join(TEXT)]))
    store.drain()
    assert {o.id for o in decision.seen[0]} == {first.id, NONE_OPTION_ID}
    info = client.get("/api/info").json()
    assert [t["id"] for t in info["types"]] == [first.id]
    assert set(info["labels"]) == {first.id, "drugi_typ"}  # etykiety także wyłączonych


def test_list_has_scores_review_and_folder_paths(gui):
    client, store, _, _ = gui
    entry = upload(client, "folder/podfolder/a.pdf", text_pdf(["\n".join(TEXT)]))
    assert entry["name"] == "a.pdf" and entry["display"] == "folder/podfolder/a.pdf"
    store.drain()
    row = client.get("/api/files").json()[0]
    assert row["version"] == 1 and row["reviewed"] is False
    scores = row["classification"]["scores"]
    assert set(scores) == set(store.registry.types) | {NONE_OPTION_ID}
    assert abs(sum(scores.values()) - 1) < 1e-6
    assert row["summary"]["confidence"] == scores[row["summary"]["type"]]

    rev = client.post(f"/api/files/{entry['id']}/review", json={"reviewed": True}).json()
    assert rev["reviewed"] is True
    assert client.post("/api/rerun").json() == {"queued": 1}
    assert client.get("/api/files").json()[0]["reviewed"] is False  # nowy wynik: do oceny od nowa
    store.drain()
    assert client.get("/api/files").json()[0]["version"] == 2


def test_batch_zip_mirrors_folder(gui):
    import io
    import zipfile

    client, store, _, _ = gui
    pdf = text_pdf(["\n".join(TEXT)])
    upload_q = {"batch": "b1"}
    for name in ["sprawa/a.pdf", "sprawa/pod/b.pdf", "sprawa/pod/x7f2a9k"]:
        res = client.post("/api/files", params={"name": name, **upload_q}, content=pdf)
        assert res.status_code == 201 and res.json()["batch"] == "b1"
    upload(client, "luzem.pdf", pdf)  # poza paczką
    early = zipfile.ZipFile(io.BytesIO(client.get("/api/batches/b1/zip").content))
    assert early.namelist() == ["BRAKI.txt"]  # nic jeszcze nie przetworzone
    store.drain()

    res = client.get("/api/batches/b1/zip", params={"name": "sprawa"})
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    assert "sprawa.zip" in res.headers["content-disposition"]
    zf = zipfile.ZipFile(io.BytesIO(res.content))
    assert sorted(zf.namelist()) == [
        "sprawa/a.json",
        "sprawa/pod/b.json",
        "sprawa/pod/x7f2a9k.json",
    ]
    assert json.loads(zf.read("sprawa/a.json"))["dokument"]["numer"] == "17"
    assert client.get("/api/batches/nie_ma/zip").status_code == 404
    bad = client.post("/api/files", params={"name": "a.pdf", "batch": "../x"}, content=pdf)
    assert bad.status_code == 422


def test_display_name_is_gui_only(gui):
    client, store, decision, (_, reg) = gui
    tid = next(iter(reg.types))
    res = client.put("/api/settings", json={"types": [{"id": tid, "name": "Krótka"}]})
    assert res.status_code == 200, res.text
    t = res.json()["types"][0]
    assert t["name"] == "Krótka" and t["default_name"] == reg.types[tid].label  # brak w names.json
    assert client.get("/api/info").json()["labels"][tid] == "Krótka"
    upload(client, "a.pdf", text_pdf(["\n".join(TEXT)]))
    store.drain()
    opts = {o.id: o for o in decision.seen[0]}
    assert opts[tid].label == reg.types[tid].label  # model dostaje label z configu
    assert store.registry.types[tid] is reg.types[tid]
    empty = client.put("/api/settings", json={"types": [{"id": tid, "name": " "}]})
    assert empty.status_code == 422


def test_download_all_jsons_and_output(gui):
    import io
    import zipfile

    client, store, _, _ = gui
    assert client.get("/api/download/jsons").status_code == 404  # brak plików
    pdf = text_pdf(["\n".join(TEXT)])
    for name in ["sprawa/a.pdf", "sprawa/a.pdf", "luzem.pdf"]:  # ta sama ścieżka dwa razy
        upload(client, name, pdf)
    upload(client, "inny.pdf", text_pdf(["Zupelnie inny dokument o pogodzie."]))
    store.drain()

    res = client.get("/api/download/jsons")
    assert res.status_code == 200 and "jsons.zip" in res.headers["content-disposition"]
    names = sorted(zipfile.ZipFile(io.BytesIO(res.content)).namelist())
    assert names == ["inny.json", "luzem.json", "sprawa/a.json", "sprawa/a_2.json"]

    zf = zipfile.ZipFile(io.BytesIO(client.get("/api/download/output").content))
    assert sorted(zf.namelist()) == [
        "output/inny.json",
        "output/luzem.json",
        "output/sprawa/a.json",
        "output/sprawa/a_2.json",
        "traces/inny.pdf.trace.json",
        "traces/luzem.pdf.trace.json",
        "traces/run_summary.json",
        "traces/sprawa/a.pdf.trace.json",
        "traces/sprawa/a.pdf_2.trace.json",
    ]
    assert json.loads(zf.read("output/inny.json")) == {}  # negatyw (ADR-6)
    rows = json.loads(zf.read("traces/run_summary.json"))
    assert {r["output"] for r in rows if r["input"] == "sprawa/a.pdf"} == {
        "sprawa/a.json",
        "sprawa/a_2.json",
    }
    assert next(r for r in rows if r["input"] == "inny.pdf")["status"] == "no_type_match"
    trace = json.loads(zf.read("traces/sprawa/a.pdf.trace.json"))
    assert trace["classification"]["scores"]
    assert client.get("/api/download/inne").status_code == 404
