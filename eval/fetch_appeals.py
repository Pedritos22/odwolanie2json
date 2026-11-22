"""Szuka opublikowanych kopii odwołań w e-Zamówieniach przez orzeczenia KIO (WP10, README 3.6).

    python -m eval.fetch_appeals --from-id 36900 --to-id 37284 [--kio data/kio ...] [--out data/web/fresh]

Dla każdego orzeczenia (lokalne PDF-y z ``--kio`` i pobrane z orzeczenia.uzp.gov.pl dla id z zakresu):
numer ogłoszenia BZP („2026/BZP 00123456”) albo TED po „Unii Europejskiej” („288651-2026”,
„2026/S 121-441673”) → tenderId (BZP: tablica ogłoszeń e-Zamówień, TED: URL dokumentów w XML
ogłoszenia z ted.europa.eu) → publiczna lista dokumentów postępowania → pliki z „odwoł” w nazwie.
ZIP-y są rozpakowywane (tylko PDF). Stan w ``<out>/_state.json``, więc przerwany przebieg można
wznowić. Wydajność: kopię odwołania publikuje ok. 1 na 10–15 postępowań z e-Zamówień.

Pobrane pliki zawierają dane firm i osób: zostają w ``data/`` (poza repo). Sprawy z ręcznymi
referencjami przenosimy do ``data/web/fresh_cases/`` i mierzymy ``python -m eval.run --split fresh``.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pypdfium2 as pdfium

USER_AGENT = "odwolania2json-eval/0.1"
BOARD = "https://ezamowienia.gov.pl/mo-board/api/v1/notice"
READ = "https://ezamowienia.gov.pl/mp-readmodels/api"
KIO_PDF = "https://orzeczenia.uzp.gov.pl/Home/PdfContent/{id}?Kind=KIO"
TED_XML = "https://ted.europa.eu/en/notice/{pub}/xml"
OCDS = re.compile(r"ocds-148610-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PAUSE = 0.5  # sekundy między zapytaniami: publiczne API, WAF blokuje szybsze serie


def get(url: str, timeout: int = 60) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def pdf_text(path: Path, pages: int = 4) -> str:
    doc = pdfium.PdfDocument(str(path))
    try:
        n = min(len(doc), pages)
        return " ".join(" ".join(doc[i].get_textpage().get_text_range() for i in range(n)).split())
    finally:
        doc.close()


def notice_refs(text: str) -> list[tuple[str, str]]:
    """Numery ogłoszenia z orzeczenia: ``("bzp", "2026/BZP 00123456")`` albo ``("ted", "288651-2026")``."""
    refs = [
        ("bzp", f"{m[1]}/BZP {m[2]}") for m in re.finditer(r"(20\d\d)\s*/\s*BZP\s*(\d{8})", text)
    ]
    for m in re.finditer(r"Unii\s*Europejskiej.{0,260}", text):
        s = m.group(0)
        if b := re.search(r"(20\d\d)\s*/\s*S\s*\d{1,3}\s*[-–]\s*(\d{5,6})", s):
            refs.append(("ted", f"{int(b[2])}-{b[1]}"))
        elif a := re.search(r"\b(\d{5,6})\s*[-–]\s*(20\d\d)\b", s):
            refs.append(("ted", f"{int(a[1])}-{a[2]}"))
    return list(dict.fromkeys(refs))[:3]


def tender_from_bzp(bzp: str) -> str | None:
    year = bzp[:4]
    q = urllib.parse.urlencode(
        {
            "NoticeType": "ContractNotice",
            "NoticeNumber": f"{bzp}/01",
            "PublicationDateFrom": f"{year}-01-01T00:00:00",
            "PublicationDateTo": f"{year}-12-31T23:59:59",
            "PageSize": 5,
        }
    )
    items = json.loads(get(f"{BOARD}?{q}")[0])
    return items[0]["tenderId"] if items else None


def tender_from_ted(pub: str) -> str | None:
    m = OCDS.search(get(TED_XML.format(pub=pub))[0].decode("utf-8", "replace"))
    return m.group(0) if m else None


def safe(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name)[:120]


def save_document(body: bytes, target: Path, out: Path) -> list[str]:
    """Zapisuje PDF albo PDF-y z ZIP-a; zwraca ścieżki względem ``out``."""
    if body[:4] == b"PK\x03\x04":
        zdir = target.with_name(target.name + "_zip")
        zdir.mkdir(parents=True, exist_ok=True)
        files = []
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                for zi in z.infolist():
                    if zi.is_dir() or not zi.filename.lower().endswith(".pdf"):
                        continue
                    if zi.file_size > 50_000_000:
                        continue
                    dst = zdir / safe(Path(zi.filename).name)
                    dst.write_bytes(z.read(zi))
                    files.append(str(dst.relative_to(out)))
        except zipfile.BadZipFile:
            return []
        return files
    if body[:4] == b"%PDF":
        dst = target if target.suffix.lower() == ".pdf" else target.with_name(target.name + ".pdf")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(body)
        return [str(dst.relative_to(out))]
    return []


def rulings(state: dict, kio_dirs: list[Path], id_from: int, id_to: int, out: Path):
    """(klucz, PDF) orzeczeń: najpierw lokalne, potem pobierane od najnowszego id."""
    for d in kio_dirs:
        for p in sorted(d.glob("*.pdf")):
            yield f"{d.name}/{p.stem}", p
    local = {p.stem for d in kio_dirs for p in d.glob("*.pdf")}
    for kid in range(id_to, id_from - 1, -1):
        key = f"uzp/{kid}"
        if key in state["rulings"] or str(kid) in local:
            continue
        p = out / "kio" / f"{kid}.pdf"
        if not p.exists():
            try:
                body, ct = get(KIO_PDF.format(id=kid))
            except Exception as exc:
                state["rulings"][key] = {"err": str(exc)[:60]}
                time.sleep(PAUSE)
                continue
            time.sleep(PAUSE)
            if not ct.startswith("application/pdf"):
                state["rulings"][key] = {"err": "nopdf"}
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)
        yield key, p


def harvest(out: Path, kio_dirs: list[Path], id_from: int, id_to: int, skip: set[str]) -> dict:
    state_file = out / "_state.json"
    state = (
        json.loads(state_file.read_text("utf-8"))
        if state_file.exists()
        else {"rulings": {}, "tenders": {}}
    )

    def save() -> None:
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), "utf-8")

    out.mkdir(parents=True, exist_ok=True)
    for key, pdf in rulings(state, kio_dirs, id_from, id_to, out):
        if key in state["rulings"]:
            continue
        try:
            text = pdf_text(pdf)
        except Exception:
            state["rulings"][key] = {"err": "badpdf"}
            continue
        sig = re.search(r"KIO\s*\d+/\d+", text)
        rec = {"sig": sig.group(0) if sig else None, "refs": notice_refs(text)}
        state["rulings"][key] = rec
        for kind, ref in rec["refs"]:
            try:
                tid = tender_from_bzp(ref) if kind == "bzp" else tender_from_ted(ref)
            except Exception as exc:
                rec.setdefault("errs", []).append(f"{kind} {ref}: {str(exc)[:50]}")
                tid = None
            time.sleep(PAUSE)
            if tid:
                rec["tender"] = tid
                break
        tid = rec.get("tender")
        if not tid or tid in state["tenders"] or any(tid.endswith(s) for s in skip):
            save()
            continue
        trec: dict = {"from": key, "sig": rec["sig"]}
        state["tenders"][tid] = trec
        try:
            docs = json.loads(get(f"{READ}/Search/GetTenderDocuments?tenderId={tid}")[0])
        except Exception as exc:
            trec["err"] = str(exc)[:60]
            save()
            time.sleep(PAUSE)
            continue
        time.sleep(PAUSE)
        trec["n_docs"] = len(docs)
        hits = [
            d
            for d in docs
            if d.get("tenderDocumentState") == "Published"
            and re.search(r"odwo[lł]", f"{d.get('name') or ''} {d.get('fileName') or ''}", re.I)
        ]
        trec["hits"] = []
        for d in hits:
            try:
                body, _ = get(f"{READ}/Tender/DownloadDocument/{tid}/{d['objectId']}", timeout=120)
            except Exception as exc:
                trec["hits"].append({"name": d.get("name"), "err": str(exc)[:60]})
                continue
            time.sleep(PAUSE)
            target = out / tid[-12:] / safe(d.get("fileName") or d["objectId"])
            trec["hits"].append({"name": d.get("name"), "files": save_document(body, target, out)})
        names = [h["name"][:50] for h in trec["hits"]]
        print(key, rec["sig"], tid[-12:], trec["n_docs"], names, flush=True)
        save()
    save()
    return state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("data/web/fresh"))
    ap.add_argument(
        "--kio", type=Path, action="append", default=[], help="katalog z PDF-ami orzeczeń"
    )
    ap.add_argument("--from-id", type=int, required=True, help="najstarsze id orzeczenia KIO")
    ap.add_argument("--to-id", type=int, required=True, help="najnowsze id orzeczenia KIO")
    ap.add_argument(
        "--skip", action="append", default=[], help="końcówka tenderId sprawy, którą już mamy"
    )
    args = ap.parse_args(argv)
    state = harvest(args.out, args.kio, args.from_id, args.to_id, set(args.skip))
    t = state["tenders"].values()
    with_files = sum(1 for r in t if any(h.get("files") for h in r.get("hits", [])))
    print(
        f"orzeczenia {len(state['rulings'])}, postępowania {len(state['tenders'])}, "
        f"z dokumentami {sum(1 for r in t if r.get('n_docs'))}, z plikami odwołań {with_files}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
