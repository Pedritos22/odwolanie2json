"""Ewaluacja end-to-end na danych organizatora (README 8). Własność: WP7.

    python -m eval.run --split dev [--oracle] [--limit 5] [--no-randomize] [--report reports/dev.json]

Kopiuje PDF-y spraw do tymczasowego ``input/`` (domyślnie pod losowymi nazwami bez
rozszerzenia, żeby nazwa nie mogła przeciec do pipeline'u, README 8.2), uruchamia to samo CLI
co organizator i porównuje wyniki z referencjami. ``--oracle`` podaje typ dokumentu wprost:
mierzy samą ekstrakcję, niezależnie od klasyfikatora.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pypdfium2 as pdfium
import yaml

from eval.metrics import Counts, Score, compare
from odwolania2json.normalize.grounding import TextIndex, account_as_written
from odwolania2json.registry import DEFAULT_CONFIG_DIR, load

DATA = Path("data/hacknation-2026/dane")
REFERENCE = {
    "odwolanie": "odwolanie.json",
    "pelnomocnictwo": "pelnomocnictwo.json",
    "przelew": "przelew.json",
}
REFERENCE_BY_PDF = {"potwierdzenie_przelewu": ("przelew", "przelew.json")}
SCANS = DATA / "skany"
SCAN_TYPES = {
    "odwolania": "odwolanie",
    "pelnomocnictwa": "pelnomocnictwo",
    "potwierdzenia": "przelew",
}
FIXES = Path("eval/reference_fixes.yaml")
NEGATIVES = Path("data/negatives")  # WP10: python -m eval.fetch_negatives
# WP10: prawdziwe sprawy opublikowane przez zamawiających; przy pozytywie leży <plik>.<typ>.json
WEB = Path("data/web/sprawy")
# świeże dane spoza strojenia (e-Zamówienia, gov.pl), ten sam układ referencji co WEB
FRESH = Path("data/web/fresh_cases")
# ślepy test: referencje pisane przed uruchomieniem pipeline'u, bez poprawek pod te sprawy
BLIND = Path("data/web/blind_cases")
# ślepy test 2: przetargi z fetch_appeals nieużyte w fresh/blind, referencje przed pierwszym przebiegiem (UWAGI.md)
BLIND2 = Path("data/web/blind2_cases")
SPLIT_ROOTS = {"web": WEB, "fresh": FRESH, "blind": BLIND, "blind2": BLIND2}


def cases(split: str, root: Path = DATA) -> list[Path]:
    """Katalogi spraw splitu; ``root`` podmienia ``dane/`` dla dev/holdout/all (np. scan-sim)."""
    if split == "skany":
        return sorted(d for kind in SCAN_TYPES for d in (SCANS / kind).glob("*") if d.is_dir())
    if split == "neg":
        return [DATA / "negatywne", *sorted(d for d in NEGATIVES.glob("*") if d.is_dir())]
    if split in SPLIT_ROOTS:
        return sorted(d for d in SPLIT_ROOTS[split].glob("*") if d.is_dir())
    out = []
    for d in sorted(root.glob("przyklad_*")):
        n = int(d.name.split("_")[1])
        if split == "all" or (split == "holdout") == (n % 3 == 0):
            out.append(d)
    return out


def reference_for(pdf: Path) -> tuple[str | None, Path | None]:
    """Typ i plik referencji dla PDF-a sprawy; ``(None, None)`` = negatyw."""
    if pdf.parent == DATA / "negatywne" or pdf.parent.parent == NEGATIVES:
        return None, None
    if pdf.parent.parent in SPLIT_ROOTS.values():  # <plik>.<typ>.json; bez niego PDF jest negatywem
        typed = re.compile(re.escape(pdf.stem) + r"\.([a-z_]+)\.json")
        refs = sorted(r for r in pdf.parent.glob("*.json") if typed.fullmatch(r.name))
        if not refs:
            return None, None
        return typed.fullmatch(refs[0].name).group(1), refs[0]
    if pdf.parent.parent.name in SCAN_TYPES:  # dane/skany/<rodzaj>/NNNN/NNNN.pdf
        return SCAN_TYPES[pdf.parent.parent.name], pdf.with_suffix(".json")
    if pdf.stem in REFERENCE:
        return pdf.stem, pdf.with_name(REFERENCE[pdf.stem])
    if pdf.stem in REFERENCE_BY_PDF:
        type_id, ref = REFERENCE_BY_PDF[pdf.stem]
        return type_id, pdf.with_name(ref)
    return None, None


def apply_fixes(case: str, type_id: str, ref: dict) -> dict:
    if not FIXES.exists():
        return ref
    for fix in yaml.safe_load(FIXES.read_text("utf-8")).get("fixes", []):
        if fix["case"] == case and fix["type"] == type_id:
            node = ref
            *parents, leaf = fix["path"].split(".")
            for p in parents:
                node = node[p]
            node[leaf] = fix["value"]
    return ref


def long_string_fields() -> set[str]:
    _, reg = load(DEFAULT_CONFIG_DIR)
    return {f.path for dt in reg.types.values() for f in dt.fields if f.compare == "long_string"}


def _pdf_text(pdf: Path) -> str:
    doc = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(page.get_textpage().get_text_range() for page in doc)
    finally:
        doc.close()


def _original(pdf: Path, root: Path) -> Path | None:
    """Ten sam plik w ``dane/``, gdy ewaluujemy kopię spoza nich (scan-sim)."""
    try:
        return DATA / pdf.relative_to(root) if root != DATA else None
    except ValueError:
        return None


def account_fields() -> set[str]:
    _, reg = load(DEFAULT_CONFIG_DIR)
    return {f.path for dt in reg.types.values() for f in dt.fields if f.type == "account_number"}


def accounts_as_written(
    ref: dict, pdf: Path, paths: set[str], original: Path | None = None
) -> dict:
    """Rachunki w referencji w zapisie z dokumentu (z „PL”, jeśli dokument go podaje).

    Ustalenie z organizatorami (README 3.4): brak „PL” w części referencji `dane/` to błąd,
    którego nie ma w zbiorze oceny. Poprawiamy referencję tą samą funkcją co pipeline. PDF bez
    warstwy tekstowej (skany UZP) zostaje bez zmian: te referencje już stosują tę zasadę.
    ``original``: PDF z warstwą tekstową, z którego powstał skan (scan-sim); zapis bierzemy z niego.
    """
    text = _pdf_text(pdf)
    if not text.strip() and original is not None and original.exists():
        text = _pdf_text(original)
    if not text.strip():
        return ref
    index = TextIndex(text)
    for path in paths:
        *parents, leaf = path.split(".")
        node = ref
        for p in parents:
            node = node.get(p) if isinstance(node, dict) else None
        if isinstance(node, dict) and isinstance(node.get(leaf), str):
            node[leaf] = account_as_written(index, node[leaf])
    return ref


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "--split",
        choices=["dev", "holdout", "all", "skany", "neg", "web", "fresh", "blind", "blind2"],
        default="dev",
    )
    ap.add_argument(
        "--oracle", action="store_true", help="typ dokumentu z nazwy (tylko ekstrakcja)"
    )
    ap.add_argument("--no-randomize", action="store_true")
    ap.add_argument(
        "--data-root",
        type=Path,
        default=DATA,
        help="katalog spraw zamiast dane/ dla dev/holdout/all, np. data/scan-sim/holdout",
    )
    ap.add_argument("--no-api", action="store_true")
    ap.add_argument(
        "--no-uncertainty", action="store_true", help="przebieg bez oznaczania niepewności"
    )
    ap.add_argument("--uncertain-output", choices=["best_guess", "empty_object"])
    ap.add_argument("--limit", type=int, help="tylko pierwsze N spraw")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--keep", type=Path, help="zostaw input/output/traces w tym katalogu")
    ap.add_argument("--errors", type=int, default=25, help="ile przykładowych błędów wypisać")
    ap.add_argument("--score-only", type=Path, help="tylko przelicz wynik z katalogu --keep")
    args = ap.parse_args(argv)
    if args.data_root != DATA and args.split not in ("dev", "holdout", "all"):
        ap.error("--data-root działa tylko z --split dev, holdout albo all")
    if args.score_only:
        work = args.score_only
        items = [
            (*i[:4], Path(i[4]) if i[4] else None)
            for i in json.loads((work / "items.json").read_text("utf-8"))
        ]
        return report(args, work, items)

    work = Path(args.keep or tempfile.mkdtemp(prefix="eval_"))
    if work.exists() and args.keep:
        shutil.rmtree(work)
    inp, out, traces = work / "input", work / "output", work / "traces"
    items, oracle, seen = [], {}, set()
    for case in cases(args.split, args.data_root)[: args.limit]:
        for pdf in sorted(case.glob("*.pdf")):
            if args.split == "neg":  # w dane/negatywne/ jeden plik leży dwa razy (README 3.2)
                digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
                if digest in seen:
                    continue
                seen.add(digest)
            type_id, ref = reference_for(pdf)
            name = pdf.name if args.no_randomize else uuid.uuid4().hex[:12]
            case_dir = (
                f"{case.parent.name}_{case.name}"
                if args.split == "skany"
                else f"neg_{case.name}"
                if args.split == "neg"
                else case.name
            )
            rel = f"{case_dir}/{name}"
            (inp / case_dir).mkdir(parents=True, exist_ok=True)
            shutil.copy2(pdf, inp / rel)
            oracle[rel] = type_id
            items.append((case_dir, pdf.name, rel, type_id, ref))
    oracle_file = work / "oracle.json"
    oracle_file.write_text(json.dumps(oracle, ensure_ascii=False, indent=1), "utf-8")
    (work / "items.json").write_text(
        json.dumps([[*i[:4], str(i[4]) if i[4] else None] for i in items], ensure_ascii=False),
        "utf-8",
    )

    cmd = [sys.executable, "-m", "odwolania2json", "--input", str(inp), "--output", str(out)]
    cmd += ["--trace", str(traces)]
    if args.oracle:
        cmd += ["--oracle-types", str(oracle_file)]
    if args.no_api:
        cmd.append("--no-api")
    if args.no_uncertainty:
        cmd.append("--no-uncertainty")
    if args.uncertain_output:
        cmd += ["--uncertain-output", args.uncertain_output]
    subprocess.run(cmd, check=True)
    return report(args, work, items)


def report(args: argparse.Namespace, work: Path, items: list) -> int:
    out, traces = work / "output", work / "traces"
    summary = {s["input"]: s for s in json.loads((traces / "run_summary.json").read_text("utf-8"))}
    long_fields, accounts = long_string_fields(), account_fields()
    score, per_type = Score(), {}
    cls_ok = cls_total = 0
    wrong: list[tuple[str, str, str | None, bool]] = []  # (plik, zapisany typ, prawda, niepewny)
    unsure_ok = 0
    for case, pdf_name, rel, type_id, ref_path in items:
        out_rel = re.sub(r"\.[^./]+$", "", rel) + ".json"
        out_file = out / out_rel
        pred = json.loads(out_file.read_text("utf-8")) if out_file.exists() else None
        s = summary.get(rel, {})
        written = (
            s.get("type") if pred else None
        )  # {} albo brak pliku: żaden typ nie trafił do output/
        if written is not None and written != type_id:
            wrong.append((f"{case}/{pdf_name}", written, type_id, bool(s.get("uncertain"))))
        elif s.get("uncertain"):
            unsure_ok += 1
        ref = (
            accounts_as_written(
                apply_fixes(case, type_id, json.loads(ref_path.read_text("utf-8"))),
                ref_path.parent / pdf_name,
                accounts,
                original=_original(ref_path.parent / pdf_name, getattr(args, "data_root", DATA)),
            )
            if ref_path
            else None
        )
        doc = f"{case}/{pdf_name}"
        compare(pred, ref, long_fields, score, doc)
        compare(pred, ref, long_fields, per_type.setdefault(type_id or "negatyw", Score()), doc)
        cls_total += 1
        cls_ok += summary.get(rel, {}).get("type") == type_id

    def fmt(c: Counts) -> str:
        return f"F1 {c.f1():.4f}  P {c.precision():.4f}  R {c.recall():.4f}  (TP {c.tp} FP {c.fp} FN {c.fn})"

    print(f"\n== {args.split}{' (oracle)' if args.oracle else ''}: {len(items)} plików, {work}")
    print(f"klasyfikacja: {cls_ok}/{cls_total}")
    unflagged = sum(1 for w in wrong if not w[3])
    print(
        f"błędne oznaczenia (zły typ w output/): {len(wrong)}, w tym bez flagi „niepewny”: "
        f"{unflagged}; poprawne, ale niepewne: {unsure_ok}"
    )
    for doc, written, truth, flagged in wrong:
        mark = "niepewny" if flagged else "BEZ FLAGI"
        print(f"  {doc}: zapisano {written}, prawda {truth or 'negatyw'} ({mark})")
    print(f"F1 ścisłe:    {fmt(score.strict)}")
    print(f"F1 UZP-like:  {fmt(score.uzp)}")
    for t, s in sorted(per_type.items()):
        print(f"  {t:<15} {fmt(s.strict)}")
    print("\npola z błędami (ścisłe):")
    worst = sorted(score.per_field.items(), key=lambda kv: kv[1].f1())
    for path, c in worst:
        if c.fp or c.fn:
            print(f"  {c.f1():.3f}  {path}  (TP {c.tp} FP {c.fp} FN {c.fn})")
    print(f"\nprzykładowe błędy (do {args.errors}):")
    for doc, key, p, r in score.errors[: args.errors]:
        print(f"  {doc}  {key}: {p!r} ≠ {r!r}")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "split": args.split,
                    "oracle": args.oracle,
                    "files": len(items),
                    "classification": [cls_ok, cls_total],
                    "wrong_labels": len(wrong),
                    "wrong_labels_unflagged": unflagged,
                    "uncertain_correct": unsure_ok,
                    "f1_strict": score.strict.f1(),
                    "f1_uzp": score.uzp.f1(),
                    "per_type": {t: s.strict.f1() for t, s in per_type.items()},
                    "per_field": {p: c.f1() for p, c in score.per_field.items()},
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            "utf-8",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
