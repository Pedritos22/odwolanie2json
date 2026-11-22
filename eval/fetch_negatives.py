"""Pobiera negatywy z publicznych źródeł do ``data/negatives/`` (WP10, README 8.1).

    python -m eval.fetch_negatives [--sources eval/negatives_sources.yaml] [--out data/negatives]

Lista źródeł jest w ``eval/negatives_sources.yaml``. Pliki, które już leżą na dysku i pasują do
listy, nie są pobierane ponownie. Pozycje z ``scan_of`` to skany bez warstwy tekstowej robione
lokalnie z innego negatywu (``eval.simulate_scans``), jak trzy skany wśród negatywów organizatora.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from pathlib import Path

import pypdfium2 as pdfium
import yaml

from eval.simulate_scans import simulate_pdf

SOURCES = Path("eval/negatives_sources.yaml")
OUT = Path("data/negatives")
USER_AGENT = "odwolania2json-eval/0.1"


def page_count(path: Path) -> int:
    doc = pdfium.PdfDocument(path)
    try:
        return len(doc)
    finally:
        doc.close()


def problem(path: Path, item: dict) -> str | None:
    """Opis niezgodności pliku z listą albo ``None``, gdy plik pasuje."""
    if not path.exists():
        return "brak pliku"
    data = path.read_bytes()
    if not data.startswith(b"%PDF"):
        return "to nie jest PDF"
    if "sha256" in item and hashlib.sha256(data).hexdigest() != item["sha256"]:
        return "inna suma sha256"
    if "pages" in item and page_count(path) != item["pages"]:
        return f"inna liczba stron ({page_count(path)} ≠ {item['pages']})"
    return None


def download(url: str, retries: int = 3) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except OSError:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--sources", type=Path, default=SOURCES)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--delay", type=float, default=0.5, help="przerwa między pobraniami (s)")
    args = ap.parse_args(argv)

    spec = yaml.safe_load(args.sources.read_text("utf-8"))
    scan = spec.get("scan_sim", {})
    items = spec["items"]
    failed = 0
    # najpierw pobrania, potem skany (skan potrzebuje pobranego źródła)
    for item in sorted(items, key=lambda i: "scan_of" in i):
        dst = args.out / item["file"]
        if "scan_of" in item:
            if dst.exists():
                continue
            src = args.out / item["scan_of"]
            if not src.exists():
                print(f"BŁĄD  {item['file']}: brak źródła skanu {item['scan_of']}", file=sys.stderr)
                failed += 1
                continue
            simulate_pdf(src, dst, scan.get("seed", 0), scan.get("dpi", 200), item["file"])
            print(f"skan  {item['file']}", file=sys.stderr)
            continue
        if problem(dst, item) is None:
            continue
        try:
            data = download(item["url"])
        except OSError as e:
            print(f"BŁĄD  {item['file']}: {e}", file=sys.stderr)
            failed += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        if why := problem(dst, item):
            # źródło mogło się zmienić; plik zostaje, ale wynik na nim trzeba sprawdzić
            print(f"UWAGA {item['file']}: {why}", file=sys.stderr)
        else:
            print(f"ok    {item['file']}", file=sys.stderr)
        time.sleep(args.delay)
    present = sum((args.out / i["file"]).exists() for i in items)
    print(f"{present}/{len(items)} negatywów w {args.out}, błędy: {failed}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
