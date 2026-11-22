"""Wybór ``czynnosc_powod_id`` na prawdziwych zarzutach z wyroków KIO (README 8, WP7).

    python -m eval.czynnosc_kio [--limit N] [--report reports/czynnosc_kio.json]
    python -m eval.czynnosc_kio --dump fragmenty.jsonl [--ids 21526,21900]   # do etykietowania

Etykiety są w ``eval/czynnosc_kio.yaml``: identyfikator wyroku na orzeczenia.uzp.gov.pl i id
czynności, której dotyczy PIERWSZY zarzut (ta sama reguła co w configu pola). Wyroki są
pobierane do ``data/kio/`` (poza repo). Z uzasadnienia brany jest fragment od zdania
o wniesieniu odwołania do opisu zarzutów i podawany wprost do tej samej decyzji ``choice``
co w pipeline'ie (pytanie i opcje z configu). Mierzy więc sam krok decyzji, bez doboru
kontekstu regexem: wyrok opisuje zarzuty w trzeciej osobie, a regex szuka ich w odwołaniu.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
import yaml

from odwolania2json.__main__ import load_dotenv
from odwolania2json.extract import CHOICE_CONTEXT_CHARS, _choice_options
from odwolania2json.llm.basal_client import BasalDecisionClient
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load

LABELS = Path("eval/czynnosc_kio.yaml")
CACHE = Path("data/kio")
URL = "https://orzeczenia.uzp.gov.pl/Home/PdfContent/{id}?Kind=KIO"
FIELD = ("odwolanie", "OdwolanieKIO.czynnosc_powod_id")
CHARGE = re.compile(
    r"(?:zarzuci[łl]\w*|zarzucaj[ąa]c\w*|zarzuca)\s+(?:\w+\s+){0,3}?zamawiające\w*", re.IGNORECASE
)
BEFORE, AFTER = 400, 1100


def fetch(kio_id: int) -> Path:
    path = CACHE / f"{kio_id}.pdf"
    if not path.exists():
        req = urllib.request.Request(
            URL.format(id=kio_id), headers={"User-Agent": "odwolania2json-eval/0.1"}
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        if not data.startswith(b"%PDF"):
            raise OSError(f"KIO {kio_id}: odpowiedź nie jest PDF-em")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        time.sleep(0.5)
    return path


def full_text(path: Path) -> str:
    doc = pdfium.PdfDocument(path)
    try:
        return " ".join(" ".join(p.get_textpage().get_text_range() for p in doc).split())
    finally:
        doc.close()


def passage(text: str) -> str | None:
    """Fragment uzasadnienia z opisem zaskarżonej czynności i zarzutów; ``None``, gdy go nie ma."""
    m = re.search(r"\b(?:Uzasadnienie|UZASADNIENIE)\b(?! zastrzeżenia)", text)
    start_at = m.end() if m else 0
    hit = CHARGE.search(text, start_at) or CHARGE.search(text)
    if hit is None:
        return None
    start_at = min(start_at, hit.start())
    start = max(start_at, hit.start() - BEFORE)
    if start > start_at:  # od początku zdania
        dot = text.find(". ", start, hit.start())
        start = dot + 2 if dot >= 0 else start
    end = min(len(text), hit.start() + AFTER)
    return text[start:end].strip()


def choice_spec():
    app, reg = load(DEFAULT_CONFIG_DIR)
    f = next(f for f in reg.types[FIELD[0]].fields if f.path == FIELD[1])
    method = next(m for m in f.methods if m.choice is not None)
    return app, method.choice.question, _choice_options(f, reg)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--labels", type=Path, default=LABELS)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--report", type=Path)
    ap.add_argument(
        "--rule",
        choices=["zarzut", "czynnosc"],
        default="zarzut",
        help="zarzut: pierwszy zarzut (reguła configu); czynnosc: pierwsza zaskarżona czynność (Q10)",
    )
    ap.add_argument("--dump", type=Path, help="zapisz fragmenty do JSONL zamiast oceniać")
    ap.add_argument("--ids", help="z --dump: identyfikatory wyroków (domyślnie: data/kio/*.pdf)")
    args = ap.parse_args(argv)

    if args.dump:
        ids = (
            [int(i) for i in args.ids.split(",")]
            if args.ids
            else sorted(int(p.stem) for p in CACHE.glob("*.pdf") if p.stem.isdigit())
        )
        with args.dump.open("w", encoding="utf-8") as out:
            for kio_id in ids:
                text = full_text(fetch(kio_id))
                sig = re.search(r"KIO\s*\d+/\d+", text[:300])
                row = {"kio_id": kio_id, "sygn": sig.group(0) if sig else None}
                out.write(json.dumps({**row, "passage": passage(text)}, ensure_ascii=False) + "\n")
        print(f"{len(ids)} fragmentów → {args.dump}", file=sys.stderr)
        return 0

    load_dotenv(Path(".env"))
    app, question, options = choice_spec()
    client = BasalDecisionClient(app.decision.basal)
    labels = yaml.safe_load(args.labels.read_text("utf-8"))["items"]
    key = "label" if args.rule == "zarzut" else "czynnosc"
    labels = [it for it in labels if it.get(key) is not None][: args.limit]
    rows, confusion = [], Counter()
    for i, it in enumerate(labels, 1):
        try:
            ctx = passage(full_text(fetch(it["kio_id"])))
        except OSError as exc:  # jeden niedostępny wyrok nie przerywa pomiaru
            print(f"[{i}] {it['sygn'] or it['kio_id']}: {exc}", file=sys.stderr)
            continue
        if ctx is None:
            print(f"[{i}] {it['sygn']}: brak fragmentu z zarzutami", file=sys.stderr)
            continue
        scores = client.choose(ctx[:CHOICE_CONTEXT_CHARS], question, options)
        pick = int(max(scores, key=lambda k: scores[k]))
        ok = pick == it[key]
        confusion[(it[key], pick)] += 1
        rows.append({**it, "pick": pick, "p": round(scores[str(pick)], 3), "ok": ok})
        print(
            f"[{i}/{len(labels)}] {it['sygn'] or it['kio_id']!s:<14} {it[key]:>2} → {pick:>2} {'ok' if ok else 'BŁĄD'}"
        )
    good = sum(r["ok"] for r in rows)
    print(f"\nreguła {args.rule}, trafność: {good}/{len(rows)} = {good / max(len(rows), 1):.3f}")
    sure = [r for r in rows if r.get("pewnosc") == "wysoka"]
    if args.rule == "zarzut" and sure:
        print(f"tylko etykiety pewne: {sum(r['ok'] for r in sure)}/{len(sure)}")
    print("błędy (prawda → wybór):", {f"{a}→{b}": n for (a, b), n in confusion.items() if a != b})
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "rule": args.rule,
                    "accuracy": good / max(len(rows), 1),
                    "n": len(rows),
                    "rows": rows,
                },
                ensure_ascii=False,
                indent=1,
            )
            + "\n",
            "utf-8",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
