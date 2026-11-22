"""Porównanie klasyfikatorów na wszystkich oznaczonych dokumentach (README 8, WP2).

    python -m eval.classify_eval [--backends keywords,llm,basal] [--out reports/klasyfikacja.json]

Dokumenty: pozytywy z ``dane/przyklad_*``, negatywy (PDF-y bez referencji, ``dane/negatywne``
i ``data/negatives`` z ``eval.fetch_negatives``)
oraz skany z ``dane/skany``. Zapisuje rozkład każdego klasyfikatora dla każdego dokumentu,
żeby kombinacje dało się liczyć bez ponownego odpytywania modeli.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from eval.run import DATA, NEGATIVES, SCAN_TYPES, reference_for
from odwolania2json.__main__ import load_dotenv
from odwolania2json.classify import (
    QUESTION,
    _decide,
    accepted_type,
    apply_exclusions,
    classification_text,
    excluded_types,
    options,
)
from odwolania2json.ingest import load as ingest_load
from odwolania2json.llm.basal_client import BasalDecisionClient
from odwolania2json.llm.decision import KeywordDecisionClient, LLMDecisionClient
from odwolania2json.llm.llm_client import make_llm_client
from odwolania2json.llm.ocr_client import make_ocr_client
from odwolania2json.models import NONE_OPTION_ID
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load


def documents() -> list[tuple[Path, str | None]]:
    docs = []
    for case in sorted(DATA.glob("przyklad_*")):
        for pdf in sorted(case.glob("*.pdf")):
            docs.append((pdf, reference_for(pdf)[0]))
    docs += [(pdf, None) for pdf in sorted((DATA / "negatywne").glob("*.pdf"))]
    docs += [(pdf, None) for pdf in sorted(NEGATIVES.glob("*/*.pdf"))]  # WP10, fetch_negatives
    for kind, type_id in SCAN_TYPES.items():
        docs += [(pdf, type_id) for pdf in sorted((DATA / "skany" / kind).glob("*/*.pdf"))]
    return docs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--backends", default="keywords,llm,basal")
    ap.add_argument("--out", type=Path, default=Path("reports/klasyfikacja.json"))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only-negatives", action="store_true", help="tylko negatywy (szybki pomiar)")
    args = ap.parse_args(argv)
    load_dotenv(Path(".env"))
    app, reg = load(DEFAULT_CONFIG_DIR)
    ocr = make_ocr_client(app)
    clients = {"keywords": KeywordDecisionClient()}
    names = args.backends.split(",")
    if "llm" in names:
        llm = make_llm_client(app)
        assert llm is not None, "LLM wyłączony w app.yaml"
        clients["llm"] = LLMDecisionClient(llm)
    if "basal" in names:
        clients["basal"] = BasalDecisionClient(app.decision.basal)
    opts = options(reg, app)
    rows = []
    docs = [d for d in documents() if not args.only_negatives or d[1] is None][: args.limit]
    for i, (pdf, truth) in enumerate(docs, 1):
        root = NEGATIVES.parent if pdf.is_relative_to(NEGATIVES) else DATA
        doc = ingest_load(pdf, root, app, ocr)
        text = classification_text(doc, app.decision.max_text_chars)
        row = {"file": str(pdf.relative_to(root)), "truth": truth or NONE_OPTION_ID, "scores": {}}
        row["excluded"] = excluded_types(text, reg)  # reguły typu z configu, jak w classify()
        row["accepted"] = accepted_type(text, reg, row["excluded"])
        for name in names:
            row["scores"][name] = clients[name].choose(text, QUESTION, opts)
        rows.append(row)
        picks = {n: max(s, key=lambda k: s[k]) for n, s in row["scores"].items()}
        print(f"[{i}/{len(docs)}] {row['file']:<60} {row['truth']:<15} {picks}", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8")
    for name in names:
        ok = sum(
            max(r["scores"][name], key=lambda k: r["scores"][name][k]) == r["truth"] for r in rows
        )
        errors = Counter(
            (r["truth"], max(r["scores"][name], key=lambda k: r["scores"][name][k]))
            for r in rows
            if max(r["scores"][name], key=lambda k: r["scores"][name][k]) != r["truth"]
        )
        print(f"{name:<9} {ok}/{len(rows)}  błędy (prawda → wybór): {dict(errors)}")
        # decyzja jak w pipeline'ie: reguły typu z configu, potem próg none_margin (classify())
        margin = app.decision.none_margin
        wrong = [r for r in rows if decide(r, name, margin) != r["truth"]]
        print(f"{'':<9} z regułami i progiem {margin}: {len(rows) - len(wrong)}/{len(rows)}")
        for r in wrong:
            print(f"{'':<11}{r['file']}: {decide(r, name, margin)} zamiast {r['truth']}")
    return 0


def decide(row: dict, backend: str, margin: float) -> str:
    if row.get("accepted"):
        return row["accepted"]
    type_id, _, _ = _decide(apply_exclusions(row["scores"][backend], row["excluded"]), margin)
    return type_id or NONE_OPTION_ID


if __name__ == "__main__":
    sys.exit(main())
