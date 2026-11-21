"""CLI: ``python -m odwolania2json --input input --output output`` (README 4.3, 13). Własność: WP8."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import pipeline
from .llm.decision import make_clients
from .models import FileSummary
from .registry import DEFAULT_CONFIG_DIR, ConfigError, load


def load_dotenv(path: Path) -> None:
    """Zmienne z ``.env`` (KLUCZ=wartość). Zmienne już ustawione w powłoce wygrywają."""
    if not path.is_file():
        return
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _line(s: FileSummary) -> str:
    target = f"→ output/{s.output}" if s.output else "→ (brak pliku)"
    if s.status == "matched":
        what = f"{s.type} (p={s.confidence:.2f})"
    elif s.status == "no_type_match":
        what = "NIE UDAŁO SIĘ DOPASOWAĆ TYPU" + (f" ({s.message})" if s.message else "")
        target += " ({})"
    else:
        what = f"BŁĄD: {s.message}"
    return f"{s.input:<45} → {what:<60} {target}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m odwolania2json",
        description="Rozpoznaje typ każdego pliku z --input i zapisuje JSON-y do --output.",
    )
    ap.add_argument("--input", type=Path, default=Path("input"))
    ap.add_argument("--output", type=Path, default=Path("output"))
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument("--trace", type=Path, help="katalog śladów (np. traces)")
    ap.add_argument("--no-api", action="store_true", help="bez modeli przez API (README 5)")
    ap.add_argument("--oracle-types", type=Path, help="(ewaluacja) JSON {plik: typ|null}")
    ap.add_argument("--strict", action="store_true", help="przerwij przy pierwszym błędzie")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv(Path(".env"))
    try:
        cfg, registry = load(args.config)
    except ConfigError as exc:
        print("Błędy konfiguracji:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 2
    if not args.input.is_dir():
        print(f"Brak katalogu wejściowego: {args.input}", file=sys.stderr)
        return 2
    oracle = json.loads(args.oracle_types.read_text("utf-8")) if args.oracle_types else None
    clients = make_clients(cfg, use_api=not args.no_api)
    summary = pipeline.run(
        args.input,
        args.output,
        cfg,
        registry,
        clients,
        trace_root=args.trace,
        type_override=oracle,
        strict=args.strict,
        on_file=lambda s: print(_line(s), flush=True),
    )
    if args.trace:
        args.trace.mkdir(parents=True, exist_ok=True)
        (args.trace / "run_summary.json").write_text(
            json.dumps([asdict(s) for s in summary.files], ensure_ascii=False, indent=2) + "\n",
            "utf-8",
        )
    counts = {
        k: sum(1 for s in summary.files if s.status == k)
        for k in ("matched", "no_type_match", "error")
    }
    print(
        f"\nPlików: {len(summary.files)}  rozpoznane: {counts['matched']}  "
        f"bez dopasowania: {counts['no_type_match']}  błędy: {counts['error']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
