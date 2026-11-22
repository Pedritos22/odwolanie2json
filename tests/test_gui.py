"""GUI (WP9): API na sztucznym typie spoza domeny, bez modeli przez API i bez wątku roboczego."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from odwolania2json.gui.app import create_app, run_info
from odwolania2json.gui.store import FileStore, safe_name

from .pdf_factory import text_pdf
from .test_pipeline import TEXT, setup


@pytest.fixture
def gui(tmp_path):
    app_cfg, reg, clients, _, _, _ = setup(tmp_path, {"dokument": {"numer": "17"}, "osoby": []})
    store = FileStore(tmp_path / "gui", app_cfg, reg, clients, None)  # bez store.start(): drain()
    client = TestClient(create_app(store, info=run_info(store, use_api=False)))
    return client, store


def upload(client, name: str, data: bytes) -> dict:
    res = client.post("/api/files", params={"name": name}, content=data)
    assert res.status_code == 201, res.text
    return res.json()


def test_upload_process_and_detail(gui):
    client, store = gui
    entry = upload(client, "x7f2a9k", text_pdf(["\n".join(TEXT)]))  # bez rozszerzenia (Q5)
    assert entry["state"] == "queued" and entry["mime"] == "application/pdf"
    store.drain()

    detail = client.get(f"/api/files/{entry['id']}").json()
    assert detail["state"] == "done"
    assert detail["summary"]["status"] == "matched"
    assert detail["summary"]["output"] == "x7f2a9k.json"
    d = detail["detail"]
    assert d["output"]["dokument"]["numer"] == "17"
    assert "Zaswiadczenie testowe" in d["pages"][0]["text"]  # tekst stron dla podświetlenia
    assert any(f["path"] == "dokument.numer" for f in d["fields"])

    out = client.get(f"/api/files/{entry['id']}/output")
    assert out.status_code == 200 and out.json() == d["output"]
    src = client.get(f"/api/files/{entry['id']}/source")
    assert src.headers["content-type"] == "application/pdf" and src.content.startswith(b"%PDF")


def test_negative_gets_empty_object(gui):
    client, store = gui
    entry = upload(client, "inny.pdf", text_pdf(["Zupelnie inny dokument o pogodzie."]))
    store.drain()
    detail = client.get(f"/api/files/{entry['id']}").json()
    assert detail["summary"]["status"] == "no_type_match"
    assert detail["detail"]["output"] == {}  # ADR-6
    assert client.get(f"/api/files/{entry['id']}/output").json() == {}


def test_info_lists_types_from_registry(gui):
    client, store = gui
    info = client.get("/api/info").json()
    assert [t["id"] for t in info["types"]] == list(store.registry.types)
    assert info["use_api"] is False
    assert all(t["fields"] for t in info["types"])


def test_rerun_delete_and_errors(gui):
    client, store = gui
    entry = upload(client, "a.pdf", text_pdf(["\n".join(TEXT)]))
    store.drain()
    assert client.post(f"/api/files/{entry['id']}/rerun").json()["state"] == "queued"
    store.drain()
    assert client.get(f"/api/files/{entry['id']}").json()["state"] == "done"
    assert client.delete(f"/api/files/{entry['id']}").status_code == 204
    assert client.get(f"/api/files/{entry['id']}").status_code == 404
    assert not (store.workdir / entry["id"]).exists()
    assert client.post("/api/files", params={"name": "pusty.pdf"}, content=b"").status_code == 400


def test_frontend_is_served(gui):
    client, _ = gui
    page = client.get("/")
    assert page.status_code == 200 and "app.js" in page.text
    assert client.get("/app.js").status_code == 200


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\x\\a:b.pdf", "a_b.pdf"),
        ("..", "plik"),
        ("ok.pdf", "ok.pdf"),
    ],
)
def test_safe_name(raw, expected):
    assert safe_name(raw) == expected
