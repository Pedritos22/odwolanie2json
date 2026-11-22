"""API HTTP GUI i serwowanie frontendu. Własność: WP9.

Endpointy (wszystko pod ``/api``, JSON):

- ``GET  /api/info``                  tryb pracy (model decyzyjny, LLM, OCR) i typy z rejestru
- ``GET  /api/files``                 lista wgranych plików ze statusem (4.3)
- ``POST /api/files?name=<nazwa>[&batch=<id>]``  wgranie pliku (surowe bajty w treści), od razu
                                      w kolejce; ``batch`` łączy pliki wgrane jednym folderem
- ``GET  /api/batches/{id}/zip``      JSON-y całej paczki w ZIP-ie (ścieżki jak w folderze)
- ``GET  /api/files/{id}``            szczegóły: ślad, tekst stron, zapisany JSON
- ``GET  /api/files/{id}/source``     oryginalny plik (podgląd PDF / obrazu w przeglądarce)
- ``GET  /api/files/{id}/output``     zapisany JSON (pobranie)
- ``POST /api/files/{id}/rerun``      ponowne przetworzenie
- ``DELETE /api/files/{id}``          usunięcie pliku i jego katalogu roboczego
- ``POST /api/files/{id}/review``     oznaczenie niepewnej decyzji jako sprawdzonej (``{"reviewed": bool}``)
- ``POST /api/rerun``                 ponowne przetworzenie wszystkich plików (po zmianie ustawień)
- ``GET|PUT|DELETE /api/settings``    typy do wykrywania i ich prompty (``gui/settings.py``);
                                      DELETE przywraca wartości z configu
- ``POST /api/types``                 nowy typ dokumentu z formularza: zapis ``config/document_types/<id>.yaml``
                                      (``gui/doctypes.py``); odpowiedź jak ``GET /api/settings``
- ``DELETE /api/types/{id}``          usunięcie typu utworzonego w GUI (typy z repozytorium tylko wyłączamy)

Typy dokumentów i etykiety pochodzą wyłącznie z rejestru (Z4): GUI nie zna nazw typów ani pól.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .doctypes import DocTypeError
from .settings import SettingsError
from .store import Entry, FileStore, safe_name

STATIC_DIR = Path(__file__).with_name("static")
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def create_app(store: FileStore, *, info: dict[str, Any] | None = None) -> FastAPI:
    app = FastAPI(title="Odwołania2JSON", docs_url="/api/docs", openapi_url="/api/openapi.json")

    def types() -> list[dict[str, Any]]:
        """Typy aktywne po nałożeniu ustawień GUI (Z4: nazwy tylko z rejestru)."""
        return [
            {
                "id": dt.id,
                "label": dt.label,
                "description": dt.classification.description,
                "fields": [
                    {"path": f.path, "type": f.type, "description": f.description}
                    for f in dt.fields
                ],
            }
            for dt in store.registry.types.values()
        ]

    def entry_or_404(fid: str) -> Entry:
        entry = store.get(fid)
        if entry is None:
            raise HTTPException(404, "nie ma takiego pliku")
        return entry

    @app.get("/api/info")
    def get_info() -> dict[str, Any]:
        return {**(info or {}), "types": types(), "labels": store.settings.labels()}

    @app.get("/api/files")
    def list_files() -> list[dict[str, Any]]:
        return [e.public() for e in store.entries()]

    @app.post("/api/files", status_code=201)
    async def upload(
        request: Request,
        name: str = Query(min_length=1),
        batch: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    ) -> dict[str, Any]:
        data = await request.body()
        if not data:
            raise HTTPException(400, "pusty plik")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"plik większy niż {MAX_UPLOAD_BYTES // 2**20} MB")
        return store.add(name, data, batch).public()

    def zip_response(data: bytes, name: str) -> Response:
        filename = (safe_name(name).rsplit(".", 1)[0] or "wyniki") + ".zip"
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )

    @app.get("/api/batches/{batch}/zip")
    def batch_zip(batch: str, name: str = Query(default="wyniki")) -> Response:
        data = store.batch_zip(batch)
        if data is None:
            raise HTTPException(404, "nie ma takiej paczki")
        return zip_response(data, name)

    @app.get("/api/download/{kind}")
    def download_all(kind: str) -> Response:
        """``jsons``: same JSON-y; ``output``: układ jak z CLI (output/, traces/, run_summary)."""
        if kind not in {"jsons", "output"}:
            raise HTTPException(404, "dostępne: jsons, output")
        data = store.zip_results(full=kind == "output")
        if data is None:
            raise HTTPException(404, "brak plików")
        return zip_response(data, kind)

    @app.get("/api/files/{fid}")
    def get_file(fid: str) -> dict[str, Any]:
        entry = entry_or_404(fid)
        return {**entry.public(), "detail": entry.detail}

    @app.get("/api/files/{fid}/source")
    def get_source(fid: str) -> FileResponse:
        entry = entry_or_404(fid)
        # inline: przeglądarka pokazuje PDF/obraz zamiast go pobierać
        return FileResponse(
            store.source_path(entry),
            media_type=entry.mime,
            headers={"Content-Disposition": "inline"},
        )

    @app.get("/api/files/{fid}/output")
    def get_output(fid: str) -> FileResponse:
        entry = entry_or_404(fid)
        path = store.output_path(entry)
        if path is None or not path.is_file():
            raise HTTPException(404, "brak zapisanego JSON-a")
        return FileResponse(path, media_type="application/json", filename=path.name)

    @app.post("/api/files/{fid}/rerun")
    def rerun(fid: str) -> dict[str, Any]:
        entry_or_404(fid)
        entry = store.rerun(fid)
        assert entry is not None
        return entry.public()

    @app.delete("/api/files/{fid}", status_code=204)
    def delete(fid: str) -> None:
        entry_or_404(fid)
        if not store.remove(fid):
            raise HTTPException(409, "plik jest właśnie przetwarzany")

    @app.post("/api/files/{fid}/review")
    async def review(fid: str, request: Request) -> dict[str, Any]:
        entry_or_404(fid)
        body = await request.json() if await request.body() else {}
        entry = store.set_reviewed(fid, bool(body.get("reviewed", True)))
        assert entry is not None
        return entry.public()

    @app.post("/api/rerun")
    def rerun_all() -> dict[str, int]:
        return {"queued": store.rerun_all()}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return store.settings.public()

    @app.put("/api/settings")
    async def put_settings(request: Request) -> dict[str, Any]:
        try:
            store.settings.update(await request.json())
        except SettingsError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:  # niepoprawny JSON w treści
            raise HTTPException(400, f"niepoprawny JSON: {exc}") from exc
        store.apply_settings()
        return store.settings.public()

    @app.delete("/api/settings")
    def reset_settings() -> dict[str, Any]:
        store.settings.reset()
        store.apply_settings()
        return store.settings.public()

    @app.post("/api/types", status_code=201)
    async def add_type(request: Request) -> dict[str, Any]:
        try:
            tid = store.add_type(await request.json())
        except DocTypeError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:  # niepoprawny JSON w treści
            raise HTTPException(400, f"niepoprawny JSON: {exc}") from exc
        return {**store.settings.public(), "created": tid}

    @app.delete("/api/types/{tid}")
    def remove_type(tid: str) -> dict[str, Any]:
        try:
            store.remove_type(tid)
        except KeyError as exc:
            raise HTTPException(404, f"nie ma typu {tid!r}") from exc
        except DocTypeError as exc:
            raise HTTPException(422, str(exc)) from exc
        return store.settings.public()

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def run_info(store: FileStore, use_api: bool) -> dict[str, Any]:
    """Co obsługuje przebieg: pokazywane w nagłówku GUI (transparentność, README 5.1)."""
    llm = store.clients.llm
    return {
        "decision": store.clients.decision.name,
        "llm": llm.name if llm else None,
        "ocr": store.ocr.name if store.ocr else None,
        "use_api": use_api,
        "none_margin": store.cfg.decision.none_margin,
        "uncertainty": store.cfg.decision.uncertain.model_dump(),
    }
