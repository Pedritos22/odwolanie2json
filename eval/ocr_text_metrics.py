"""Jakość OCR na `scan-sim` względem oryginalnej warstwy tekstowej (README 8.1, ADR-2).

    python -m eval.ocr_text_metrics --original data/hacknation-2026/dane \\
        --scanned data/scan-sim/holdout [--report reports/ocr.json]
        [--backend endpoint --base-url https://<host>/v1 --model ... --revision ...]

Wzorcem jest warstwa tekstowa PDF-a, z którego powstał skan, więc nic nie trzeba ręcznie
przepisywać. Liczymy CER i WER po scaleniu białych znaków oraz osobno błąd polskich znaków
diakrytycznych i cyfr (NIP, kwoty, sygnatury), bo to one psują pola wyniku. Inna kolejność
czytania (np. kolumny) zawyża CER, więc liczby porównujemy między modelami, a nie z zerem.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
from rapidfuzz.distance import Levenshtein

from odwolania2json import ingest
from odwolania2json.ingest import pdf
from odwolania2json.llm.ocr_client import make_ocr_client, with_overrides
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load

DIACRITICS = frozenset("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


@dataclass
class Counts:
    """Liczniki sumowane po stronach (micro), żeby długie strony ważyły więcej."""

    chars: int = 0
    char_errors: int = 0
    words: int = 0
    word_errors: int = 0
    diacritics: int = 0
    diacritics_ok: int = 0
    digits: int = 0
    digits_ok: int = 0
    pages: int = 0
    pages_failed: int = 0
    flags: dict[str, int] = field(default_factory=dict)

    def add(self, other: Counts) -> None:
        for name, value in asdict(other).items():
            if name == "flags":
                for flag, n in value.items():
                    self.flags[flag] = self.flags.get(flag, 0) + n
            else:
                setattr(self, name, getattr(self, name) + value)

    def summary(self) -> dict[str, float | int | dict[str, int]]:
        ratio = lambda a, b: round(a / b, 4) if b else None  # noqa: E731
        return {
            "pages": self.pages,
            "pages_failed": self.pages_failed,
            "cer": ratio(self.char_errors, self.chars),
            "wer": ratio(self.word_errors, self.words),
            "diacritics_error": ratio(self.diacritics - self.diacritics_ok, self.diacritics),
            "digits_error": ratio(self.digits - self.digits_ok, self.digits),
            "flags": dict(sorted(self.flags.items())),
        }


def _matched(reference: str, hypothesis: str, alphabet) -> tuple[int, int]:
    """Ile znaków z ``alphabet`` w referencji ma identyczny odpowiednik w dopasowaniu."""
    total = sum(1 for c in reference if alphabet(c))
    ok = 0
    for op in Levenshtein.opcodes(reference, hypothesis):
        if op.tag == "equal":
            ok += sum(1 for c in reference[op.src_start : op.src_end] if alphabet(c))
    return total, ok


def compare(reference: str, hypothesis: str) -> Counts:
    ref, hyp = normalize(reference), normalize(hypothesis)
    ref_words, hyp_words = ref.split(), hyp.split()
    diacritics, diacritics_ok = _matched(ref, hyp, DIACRITICS.__contains__)
    digits, digits_ok = _matched(ref, hyp, str.isdigit)
    return Counts(
        chars=len(ref),
        char_errors=Levenshtein.distance(ref, hyp),
        words=len(ref_words),
        word_errors=Levenshtein.distance(ref_words, hyp_words),
        diacritics=diacritics,
        diacritics_ok=diacritics_ok,
        digits=digits,
        digits_ok=digits_ok,
        pages=1,
    )


def text_layer(path: Path) -> list[str]:
    doc = pdfium.PdfDocument(path)
    try:
        return [info.text for info in pdf.analyze(doc)]
    finally:
        doc.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--original", type=Path, required=True)
    ap.add_argument("--scanned", type=Path, required=True)
    ap.add_argument("--backend", choices=["tesseract", "endpoint"], help="domyślnie z app.yaml")
    ap.add_argument("--base-url", default=os.environ.get("OCR_BASE_URL"), help="backend endpoint")
    ap.add_argument("--model", help="nadpisuje ocr.endpoint.model (porównanie wariantów, ADR-2)")
    ap.add_argument("--revision", help="nadpisuje ocr.endpoint.revision")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument("--report", type=Path, help="zapis wyniku w JSON")
    ap.add_argument("--limit", type=int, help="tylko pierwsze N plików")
    args = ap.parse_args(argv)

    app, _ = load(args.config)
    try:
        app = with_overrides(
            app,
            backend=args.backend,
            base_url=args.base_url,
            model=args.model,
            revision=args.revision,
        )
    except ValueError as exc:
        ap.error(str(exc))
    client = make_ocr_client(app)
    assert client is not None

    files = sorted(
        p
        for p in args.scanned.rglob("*.pdf")
        if (args.original / p.relative_to(args.scanned)).exists()
    )
    if args.limit:
        files = files[: args.limit]
    total, per_kind = Counts(), defaultdict(Counts)
    for path in files:
        rel = path.relative_to(args.scanned)
        reference = text_layer(args.original / rel)
        doc = ingest.load(path, args.scanned, app, client)
        file_counts = Counts()
        for page, ref in zip(doc.pages, reference, strict=False):
            counts = compare(ref, page.text) if page.source == "ocr" else Counts(pages=1)
            counts.pages_failed = int(page.source != "ocr")
            counts.flags = {f: 1 for f in page.flags}
            file_counts.add(counts)
        total.add(file_counts)
        per_kind[path.stem].add(file_counts)
        s = file_counts.summary()
        print(
            f"{rel}: CER {s['cer']}  diakrytyki {s['diacritics_error']}  cyfry {s['digits_error']}",
            file=sys.stderr,
        )

    report = {
        "model": client.name,
        "scanned": str(args.scanned),
        "files": len(files),
        "total": total.summary(),
        "per_file_kind": {k: v.summary() for k, v in sorted(per_kind.items())},
    }
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, "utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
