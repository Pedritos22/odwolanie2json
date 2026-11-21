"""Test dymny endpointu OCR (WP1/WP11): czyta plik przez ingest i wypisuje tekst stron.

    python scripts/ocr_smoke.py "<plik.pdf>" --base-url https://<host>/v1 [--pages 1,2] [--chars 600]

Klucz bierze ze zmiennej z ``ocr.api_key_env`` (domyślnie OCR_API_KEY). Pozostałe ustawienia
z ``config/app.yaml``. Kod wyjścia 1, gdy żadna strona nie dała tekstu z OCR.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

from odwolania2json import ingest
from odwolania2json.llm.ocr_client import make_ocr_client
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--base-url", default=os.environ.get("OCR_BASE_URL"))
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument("--pages", help="numery stron od 1, np. 1,2")
    ap.add_argument("--chars", type=int, default=600, help="ile znaków tekstu pokazać na stronę")
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    app, _ = load(args.config)
    update = {"enabled": True}
    if args.base_url:
        update["base_url"] = args.base_url
    if args.no_cache:
        update["cache_dir"] = None
    try:
        app = app.model_copy(update={"ocr": app.ocr.model_validate(app.ocr.model_dump() | update)})
    except ValueError as exc:
        ap.error(f"{exc} (podaj --base-url albo OCR_BASE_URL)")
    client = make_ocr_client(app)
    assert client is not None

    start = time.monotonic()
    path = args.file.resolve()
    doc = ingest.load(path, path.parent, app, client)
    elapsed = time.monotonic() - start

    wanted = {int(p) - 1 for p in args.pages.split(",")} if args.pages else None
    print(f"{args.file}  model={client.name}  stron={len(doc.pages)}  czas={elapsed:.1f}s")
    print(f"flagi dokumentu: {sorted(doc.flags)}")
    for page in doc.pages:
        if wanted is not None and page.index not in wanted:
            continue
        conf = f"{page.ocr_confidence:.3f}" if page.ocr_confidence is not None else "-"
        print(
            f"\n--- strona {page.index + 1}: {page.source}, pewność {conf}, flagi {sorted(page.flags)}"
        )
        print(page.text[: args.chars])
    if message := ingest.unreadable_message(doc):
        print(f"\nBŁĄD: {message}", file=sys.stderr)
    return 0 if any(p.source == "ocr" and p.text.strip() for p in doc.pages) else 1


if __name__ == "__main__":
    sys.exit(main())
