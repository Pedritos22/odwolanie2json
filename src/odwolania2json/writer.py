"""Zapis wyniku i śladu (README 4). Własność: WP0."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Candidate, DocumentResult
from .registry import AppConfig


def dumps(data: Any) -> str:
    """Format jak w ``dane/``: UTF-8, wcięcie 2, polskie znaki wprost, znak nowej linii na końcu."""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def write(
    result: DocumentResult, output_path: Path, trace_path: Path | None, cfg: AppConfig
) -> Path | None:
    """Zapisuje JSON wyniku (albo ``{}`` dla negatywu, ADR-6) i ślad. Zwraca ścieżkę wyniku."""
    written: Path | None = None
    data = result.output
    if data is None and cfg.negative_output == "empty_object":
        data = {}
    if data is not None or cfg.negative_output == "empty_file":
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(dumps(data) if data is not None else "", "utf-8")
        written = output_path
    if trace_path is not None:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text(dumps(trace(result)), "utf-8")
    return written


def _cand(c: Candidate | None) -> dict[str, Any] | None:
    if c is None:
        return None
    return {
        "value": c.value,
        "raw": c.raw,
        "method": c.method,
        "valid": c.valid,
        "notes": list(c.notes),
        "span": list(c.span) if c.span else None,
    }


def trace(result: DocumentResult) -> dict[str, Any]:
    doc = result.document
    cls = result.classification
    return {
        "input": doc.rel_path.as_posix(),
        "sha256": doc.sha256,
        "mime": doc.mime,
        "pages": [
            {
                "index": p.index,
                "source": p.source,
                "chars": len(p.text),
                "ocr_confidence": p.ocr_confidence,
                "flags": sorted(p.flags),
            }
            for p in doc.pages
        ],
        "flags": sorted(doc.flags),
        "status": result.status,
        "classification": None
        if cls is None
        else {
            "type": cls.type_id,
            "confidence": cls.confidence,
            "method": cls.method,
            "scores": cls.scores,
            "rationale": cls.rationale,
            "uncertain": list(cls.uncertain),
        },
        "fields": [
            {
                "path": f.path,
                "value": f.value,
                "chosen": _cand(f.chosen),
                "rejected": [_cand(c) for c in f.rejected],
            }
            for f in result.fields
        ],
        "errors": list(result.errors),
    }
