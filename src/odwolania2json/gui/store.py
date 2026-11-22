"""Pliki wgrane przez GUI i kolejka ich przetwarzania. Własność: WP9.

Każdy plik dostaje własny katalog roboczy ``<workdir>/<id>/`` z podkatalogami ``input/``
i ``output/`` oraz śladem ``trace.json``. Jeden wątek roboczy przetwarza pliki po kolei,
żeby nie przeciążać endpointów modeli. Stan jest w pamięci: restart serwera zaczyna od zera.
"""

from __future__ import annotations

import io
import json
import logging
import queue
import re
import shutil
import threading
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from .. import pipeline, writer
from ..ingest import formats
from ..models import Clients, DocumentResult, FileSummary, OCRClient
from ..registry import AppConfig, Registry
from . import doctypes
from .settings import GuiSettings

log = logging.getLogger(__name__)

State = Literal["queued", "processing", "done"]
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str) -> str:
    """Sama nazwa pliku, bez katalogów i znaków niedozwolonych w Windows."""
    base = _UNSAFE.sub("_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return base or "plik"


@dataclass
class Entry:
    id: str
    name: str
    size: int
    mime: str
    created: float
    display: str = ""  # nazwa do wyświetlenia, przy folderze ze ścieżką względną
    state: State = "queued"
    summary: FileSummary | None = None
    detail: dict[str, Any] | None = field(default=None, repr=False)
    version: int = 0  # liczba zakończonych przetworzeń (unieważnia podręczny JSON w GUI)
    reviewed: bool = False  # developer sprawdził niepewną decyzję
    batch: str | None = None  # wspólny identyfikator plików wgranych jednym folderem

    def public(self) -> dict[str, Any]:
        """Wiersz listy plików w API: bez tekstu stron, z rozkładem klasyfikacji."""
        cls = self.detail.get("classification") if self.detail else None
        return {
            "id": self.id,
            "name": self.name,
            "display": self.display or self.name,
            "size": self.size,
            "mime": self.mime,
            "created": self.created,
            "state": self.state,
            "version": self.version,
            "reviewed": self.reviewed,
            "batch": self.batch,
            "summary": asdict(self.summary) if self.summary else None,
            "classification": cls,
        }


class FileStore:
    def __init__(
        self,
        workdir: Path,
        cfg: AppConfig,
        registry: Registry,
        clients: Clients,
        ocr: OCRClient | None,
    ) -> None:
        self.workdir = Path(workdir)
        self.clients, self.ocr = clients, ocr
        # ustawienia GUI (typy, prompty) nakładane w pamięci na config, README 13
        self.settings = GuiSettings(self.workdir / "settings.json", cfg, registry)
        self._active = self.settings.apply()  # (config, rejestr): podmieniane jedną operacją
        self._entries: dict[str, Entry] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker: threading.Thread | None = None

    @property
    def cfg(self) -> AppConfig:
        return self._active[0]

    @property
    def registry(self) -> Registry:
        return self._active[1]

    # --- API magazynu --------------------------------------------------------

    def add(self, name: str, data: bytes, batch: str | None = None) -> Entry:
        fid = uuid.uuid4().hex[:12]
        display = name.replace("\\", "/").strip("/") or "plik"
        entry = Entry(fid, safe_name(name), len(data), formats.detect(data), time.time(), display)
        entry.batch = batch
        src = self._input_path(entry)
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(data)
        with self._lock:
            self._entries[fid] = entry
        self._queue.put(fid)
        return entry

    def entries(self) -> list[Entry]:
        with self._lock:
            return sorted(self._entries.values(), key=lambda e: e.created)

    def get(self, fid: str) -> Entry | None:
        with self._lock:
            return self._entries.get(fid)

    def rerun(self, fid: str) -> Entry | None:
        with self._lock:
            entry = self._entries.get(fid)
            if entry is None or entry.state != "done":
                return entry
            entry.state, entry.summary, entry.detail = "queued", None, None
            entry.reviewed = False
        self._queue.put(fid)
        return entry

    def rerun_all(self) -> int:
        """Ponownie przetwarza wszystkie zakończone pliki (np. po zmianie ustawień)."""
        ids = [e.id for e in self.entries() if e.state == "done"]
        for fid in ids:
            self.rerun(fid)
        return len(ids)

    def set_reviewed(self, fid: str, reviewed: bool) -> Entry | None:
        with self._lock:
            entry = self._entries.get(fid)
            if entry is not None:
                entry.reviewed = reviewed
            return entry

    def apply_settings(self) -> None:
        """Nowe ustawienia obowiązują od następnego przetworzenia pliku."""
        self._active = self.settings.apply()

    def replace_registry(self, registry: Registry) -> None:
        """Rejestr wczytany od nowa (nowy albo usunięty typ). Ustawienia z pliku zostają."""
        old = self.settings
        self.settings = GuiSettings(old.path, old.base_cfg, registry)
        self._active = self.settings.apply()

    def add_type(self, raw: Any) -> str:
        """Nowy typ z formularza GUI zapisany w ``config/document_types/`` (``gui/doctypes.py``)."""
        tid, registry = doctypes.create(self.settings.base_registry, raw)
        self.replace_registry(registry)
        return tid

    def remove_type(self, tid: str) -> None:
        self.replace_registry(doctypes.delete(self.settings.base_registry, tid))

    def remove(self, fid: str) -> bool:
        with self._lock:
            entry = self._entries.get(fid)
            if entry is None or entry.state == "processing":
                return False
            del self._entries[fid]
        shutil.rmtree(self.workdir / fid, ignore_errors=True)
        return True

    def batch_zip(self, batch: str) -> bytes | None:
        """JSON-y jednej paczki (folderu) w ZIP-ie; ``None``, gdy paczka nie istnieje."""
        return self.zip_results(batch=batch)

    def zip_results(self, *, batch: str | None = None, full: bool = False) -> bytes | None:
        """Wyniki w ZIP-ie, ścieżki jak w folderze wejściowym (``output/`` odwzorowuje ``input/``).

        ``full=False``: same JSON-y. ``full=True``: układ jak z CLI (README 4, 5):
        ``output/…/*.json``, ``traces/…/<plik>.trace.json`` i ``traces/run_summary.json``.
        ``batch``: tylko pliki tej paczki. ``None``, gdy nie ma żadnego pliku. Pliki jeszcze
        nieprzetworzone albo bez JSON-a pomijamy, a ich listę zapisujemy w ``BRAKI.txt``.
        """
        entries = [e for e in self.entries() if batch is None or e.batch == batch]
        if not entries:
            return None
        out_dir, trace_dir = ("output/", "traces/") if full else ("", "")
        buf = io.BytesIO()
        used: set[str] = set()
        missing: list[str] = []
        summaries: list[dict[str, Any]] = []
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for e in entries:
                out = self.output_path(e) if e.state == "done" else None
                display = e.display or e.name
                if out is None or not out.is_file():
                    missing.append(display)
                    continue
                folder, _, src_name = display.rpartition("/")
                prefix = f"{folder}/" if folder else ""
                stem, dot, ext = out.name.rpartition(".")
                rel, suffix, n = prefix + out.name, "", 2
                while rel in used:  # ta sama nazwa w tym samym folderze (wgrana dwa razy)
                    suffix, n = f"_{n}", n + 1
                    rel = f"{prefix}{stem}{suffix}{dot}{ext}"
                used.add(rel)
                zf.write(out, out_dir + rel)
                if not full:
                    continue
                trace = self.workdir / e.id / "trace.json"
                if trace.is_file():
                    zf.write(trace, f"{trace_dir}{prefix}{src_name}{suffix}.trace.json")
                if e.summary is not None:
                    summaries.append({**asdict(e.summary), "input": display, "output": rel})
            if full:
                zf.writestr(
                    f"{trace_dir}run_summary.json",
                    json.dumps(summaries, ensure_ascii=False, indent=2) + "\n",
                )
            if missing:
                zf.writestr("BRAKI.txt", "Bez JSON-a (w trakcie albo błąd):\n" + "\n".join(missing))
        return buf.getvalue()

    def source_path(self, entry: Entry) -> Path:
        return self._input_path(entry)

    def output_path(self, entry: Entry) -> Path | None:
        if entry.summary is None or entry.summary.output is None:
            return None
        return self.workdir / entry.id / "output" / entry.summary.output

    # --- przetwarzanie -------------------------------------------------------

    def start(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(target=self._loop, name="gui-worker", daemon=True)
            self._worker.start()

    def drain(self) -> None:
        """Przetwarza kolejkę w bieżącym wątku (testy, tryb bez wątku roboczego)."""
        while True:
            try:
                fid = self._queue.get_nowait()
            except queue.Empty:
                return
            self._run(fid)

    def _loop(self) -> None:
        while True:
            self._run(self._queue.get())

    def _run(self, fid: str) -> None:
        entry = self.get(fid)
        if entry is None or entry.state != "queued":
            return
        entry.state = "processing"
        try:
            summary, detail = self._process(entry)
        except Exception as exc:  # nie zabijamy wątku roboczego
            log.exception("GUI: błąd pliku %s", entry.name)
            summary = FileSummary(entry.name, "error", None, None, None, str(exc))
            detail = {"errors": [str(exc)], "pages": [], "fields": [], "output": None}
        entry.summary, entry.detail, entry.state = summary, detail, "done"
        entry.version += 1

    def _input_path(self, entry: Entry) -> Path:
        return self.workdir / entry.id / "input" / entry.name

    def _process(self, entry: Entry) -> tuple[FileSummary, dict[str, Any]]:
        """Jeden plik tą samą ścieżką co ``pipeline.run`` (README 4, 5)."""
        cfg, registry = self._active  # spójna para na cały plik
        root = self.workdir / entry.id
        src, inp = self._input_path(entry), root / "input"
        out_rel = pipeline.output_names([src], inp)[src]
        out_path = root / "output" / out_rel
        try:
            result = pipeline.process(src, inp, cfg, registry, self.clients, self.ocr)
        except Exception as exc:  # jak w pipeline.run: błąd przed wynikiem daje {} (4.2)
            log.exception("GUI: błąd pliku %s", entry.name)
            written = None
            if cfg.negative_output == "empty_object":
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(writer.dumps({}), "utf-8")
                written = out_path
            out = out_rel.as_posix() if written else None
            detail = {"errors": [str(exc)], "pages": [], "fields": []}
            detail["output"] = {} if written else None
            return FileSummary(entry.name, "error", None, None, out, str(exc)), detail
        written = writer.write(result, out_path, root / "trace.json", cfg)
        cls = result.classification
        summary = FileSummary(
            entry.name,
            result.status,
            cls.type_id if cls else None,
            cls.confidence if cls else None,
            out_rel.as_posix() if written else None,
            result.errors[0] if result.errors else (cls.rationale if cls else None),
            cls.uncertain if cls else (),
        )
        return summary, self._detail(result, written)

    @staticmethod
    def _detail(result: DocumentResult, written: Path | None) -> dict[str, Any]:
        """Ślad (README 5) uzupełniony o tekst stron i zapisany JSON: dane widoku obok siebie."""
        detail = writer.trace(result)
        for page, src in zip(detail["pages"], result.document.pages, strict=True):
            page["text"] = src.text
        raw = written.read_text("utf-8") if written else None
        detail["output"] = json.loads(raw) if raw else None
        return detail
