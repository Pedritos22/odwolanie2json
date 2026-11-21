"""Przebieg: wszystkie pliki z ``input/`` → JSON-y w ``output/`` (README 4, 5). Własność: WP0.

Błąd jednego pliku nie zatrzymuje przebiegu: plik dostaje JSON według 4.2 i status ``error``.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path

from . import assemble, classify, extract, ingest, normalize, writer
from .llm.ocr_client import make_ocr_client
from .models import (
    Classification,
    Clients,
    DocumentResult,
    FileSummary,
    OCRClient,
    RunSummary,
)
from .registry import AppConfig, Registry

log = logging.getLogger(__name__)

SKIP_NAMES = frozenset({"Thumbs.db", "desktop.ini"})
CLASSIFY = object()  # brak nadpisania typu: klasyfikujemy (tryb oracle podaje typ wprost)


def input_files(input_root: Path) -> list[Path]:
    """Wszystkie pliki drzewa, bez ukrytych i systemowych, w stałej kolejności."""
    files = []
    for p in sorted(input_root.rglob("*")):
        rel = p.relative_to(input_root)
        if not p.is_file() or p.name in SKIP_NAMES:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        files.append(p)
    return files


def output_names(files: list[Path], input_root: Path) -> dict[Path, Path]:
    """Ścieżka względna wyniku dla każdego pliku (README 4.1), z obsługą kolizji."""
    out: dict[Path, Path] = {}
    taken: set[str] = set()
    for p in files:
        rel = p.relative_to(input_root)
        name = (rel.stem if rel.suffix else rel.name) + ".json"
        candidate = rel.with_name(name)
        if candidate.as_posix().lower() in taken:
            candidate = rel.with_name(rel.name + ".json")
            log.warning("kolizja nazw wyniku: %s → %s", rel, candidate)
        taken.add(candidate.as_posix().lower())
        out[p] = candidate
    return out


def process(
    path: Path,
    input_root: Path,
    cfg: AppConfig,
    registry: Registry,
    clients: Clients,
    ocr: OCRClient | None,
    type_override: str | object | None = CLASSIFY,
) -> DocumentResult:
    doc = ingest.load(path, input_root, cfg, ocr)
    if message := ingest.unreadable_message(doc):
        return DocumentResult(doc, "error", None, (), None, (message,))
    if "NIEZNANY_FORMAT" in doc.flags:
        cls = Classification(None, 1.0, {}, "format", "nieobsługiwany format pliku")
    elif type_override is not CLASSIFY:
        cls = Classification(type_override, 1.0, {}, "oracle")  # type: ignore[arg-type]
    else:
        cls = classify.classify(doc, registry, cfg, clients.decision)
    if cls.type_id is None:
        return DocumentResult(doc, "no_type_match", cls, (), None, ())
    if cls.uncertain and cfg.decision.uncertain.output == "empty_object":
        # niepewny typ: {} jak dla negatywu, bez ekstrakcji (decision.uncertain.output)
        return DocumentResult(doc, "matched", cls, (), None, ())
    dt = registry.types[cls.type_id]
    candidates = extract.extract(doc, dt, cfg, clients, registry)
    fields = normalize.resolve(candidates, dt, doc)
    return DocumentResult(doc, "matched", cls, tuple(fields), assemble.build(dt, fields), ())


def run(
    input_root: Path,
    output_root: Path,
    cfg: AppConfig,
    registry: Registry,
    clients: Clients,
    *,
    trace_root: Path | None = None,
    type_override: Mapping[str, str | None] | None = None,
    strict: bool = False,
    on_file: Callable[[FileSummary], None] | None = None,
) -> RunSummary:
    files = input_files(input_root)
    names = output_names(files, input_root)
    ocr = make_ocr_client(cfg)
    summaries = []
    for path in files:
        rel = path.relative_to(input_root)
        out_path = output_root / names[path]
        trace_path = trace_root / rel.parent / f"{rel.name}.trace.json" if trace_root else None
        override: str | object | None = CLASSIFY
        if type_override is not None:
            override = type_override.get(rel.as_posix())
        try:
            result = process(path, input_root, cfg, registry, clients, ocr, override)
        except Exception as exc:
            if strict:
                raise
            log.error("błąd pliku %s: %s", rel, exc)
            summary = FileSummary(rel.as_posix(), "error", None, None, None, f"{exc}")
            if trace_path:
                trace_path.parent.mkdir(parents=True, exist_ok=True)
                trace_path.write_text(traceback.format_exc(), "utf-8")
            if cfg.negative_output == "empty_object":
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text("{}\n", "utf-8")
                summary = FileSummary(
                    rel.as_posix(), "error", None, None, names[path].as_posix(), f"{exc}"
                )
            summaries.append(summary)
            if on_file:
                on_file(summary)
            continue
        written = writer.write(result, out_path, trace_path, cfg)
        cls = result.classification
        message = result.errors[0] if result.errors else (cls.rationale if cls else None)
        summary = FileSummary(
            rel.as_posix(),
            result.status,
            cls.type_id if cls else None,
            cls.confidence if cls else None,
            names[path].as_posix() if written else None,
            message,
            cls.uncertain if cls else (),
        )
        summaries.append(summary)
        if on_file:
            on_file(summary)
    return RunSummary(tuple(summaries))
