"""Trafność pól ``choice`` na oznaczonych dokumentach (README 6, 8). Własność: WP7.

    python -m eval.choice_eval [--config config] [--out reports/choice.json]

Dla każdego pola z metodą ``choice`` poza listami (np. ``OdwolanieKIO.czynnosc_powod_id``)
uruchamia tę samą ścieżkę co pipeline (``extract._choice_candidates``) na dokumentach z
``dane/przyklad_*`` i ``dane/skany``, z typem znanym z referencji. Mierzy samą decyzję,
bez klasyfikacji i bez LLM, więc działa w kilka minut.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from eval.classify_eval import documents
from eval.metrics import flatten
from eval.run import DATA, reference_for
from odwolania2json.__main__ import load_dotenv
from odwolania2json.extract import _choice_candidates, document_text
from odwolania2json.ingest import load as ingest_load
from odwolania2json.llm.decision import make_clients
from odwolania2json.llm.ocr_client import make_ocr_client
from odwolania2json.normalize.grounding import TextIndex
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument("--out", type=Path, help="zapis decyzji dla każdego dokumentu (JSON)")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    load_dotenv(Path(".env"))
    app, reg = load(args.config)
    clients = make_clients(app)
    ocr = make_ocr_client(app)
    fields = {
        t: [f for f in dt.fields if "[]" not in f.path and any(m.choice for m in f.methods)]
        for t, dt in reg.types.items()
    }

    # pypdfium2 nie jest bezpieczny wątkowo: tekst czytamy po kolei, model pytamy równolegle
    jobs = []
    for pdf, type_id in documents()[: args.limit]:
        if type_id is None or not fields.get(type_id):
            continue
        ref = flatten(json.loads(reference_for(pdf)[1].read_text("utf-8")))
        dt = reg.types[type_id]
        text = document_text(ingest_load(pdf, DATA, app, ocr), dt, app.llm.max_text_chars)
        group = "skany" if pdf.relative_to(DATA).parts[0] == "skany" else "dane"
        for f in fields[type_id]:
            jobs.append((str(pdf.relative_to(DATA)), group, f, text, ref.get(f.path)))

    def decide(job):
        doc, group, f, text, gold = job
        cands = _choice_candidates(f, text, reg, clients, TextIndex(text))
        pred = cands[0].value if cands else None
        conf = cands[0].confidence if cands else None
        notes = list(cands[0].notes) if cands else []
        return {"doc": doc, "group": group, "field": f.path, "gold": gold, "pred": pred,
                "confidence": conf, "notes": notes}  # fmt: skip

    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(decide, jobs))

    stats: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        s = stats[(r["field"], r["group"])]
        s[0] += r["pred"] == r["gold"]
        s[1] += 1
    print(f"model decyzyjny: {clients.decision.name}")
    for (path, group), (ok, n) in sorted(stats.items()):
        print(f"{path:<45} {group:<6} {ok}/{n}")
    for r in rows:
        if r["pred"] != r["gold"]:
            print(f"  błąd: {r['doc']}  {r['field']}: {r['pred']!r} ≠ {r['gold']!r}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
