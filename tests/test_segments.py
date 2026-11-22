"""Segmenty, regex w elementach listy i numeracja elementów z LLM (README 6.2, WP3)."""

from __future__ import annotations

from odwolania2json.extract.segments import find_segments
from odwolania2json.registry import SegmentSpec

TEXT = """Zamawiajacy:
1) Zamawiajacy - Lider:
Gmina A
NIP: 111-111-11-11
2) Zamawiajacy - Partner:
Spolka B
KRS: 0000000002, NIP: 2222222222
Odwolujacy:
Firma C
NIP: 3333333333
Wykonawca wybrany:
Firma D
KRS: 0000000004
ODWOLANIE
tresc"""

SEGMENTS = {
    "odw": SegmentSpec(start=r"^Odwolujacy:", end=(r"^Zamawiajacy:", r"^(?:Wykonawca|ODWOLANIE)")),
    "zam": SegmentSpec(start=r"^Zamawiajacy:", end=r"^Odwolujacy:", split=r"^\d+\)"),
    "brak": SegmentSpec(start=r"^Nie ma takiej etykiety"),
    "w_zam": SegmentSpec(start=r"^Spolka", within="zam"),
}


def _texts(sid: str) -> list[str]:
    return [TEXT[s:e] for s, e in find_segments(SEGMENTS, TEXT, {})[sid]]


def test_segment_ends_at_first_end_label():
    [odw] = _texts("odw")
    assert "Firma C" in odw and "3333333333" in odw
    assert "Firma D" not in odw  # „Wykonawca wybrany” kończy blok odwołującego


def test_split_gives_list_elements_in_order():
    parts = _texts("zam")
    assert [p.splitlines()[1] for p in parts] == ["Gmina A", "Spolka B"]
    assert "Odwolujacy" not in parts[-1]


def test_missing_segment_is_empty_and_within_searches_inside_parent():
    assert _texts("brak") == []
    [inner] = _texts("w_zam")
    assert inner.startswith("Spolka B")


def test_regex_in_list_elements(tmp_path):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load
    from odwolania2json.llm.decision import KeywordDecisionClient
    from odwolania2json.models import Clients
    from odwolania2json.registry import load

    from .pdf_factory import text_pdf
    from .test_registry import make_config

    def doctype(t):
        t["segments"]["strony"] = {"start": r"(?m)^Zamawiajacy:", "split": r"(?m)^\d+\)"}
        t["lists"]["osoby[]"]["segment"] = "strony"
        t["fields"].append(
            {"path": "osoby[].nip", "type": "nip", "methods": [{"regex": r"NIP: (?P<v>[\d-]+)"}]}
        )

    from .test_registry import mutate

    cfg_dir = make_config(tmp_path, doctype=mutate(doctype))
    app, reg = load(cfg_dir)
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf([TEXT]))
    doc = ingest_load(pdf, tmp_path, app, None)
    cands = extract(doc, reg.types["zaswiadczenie"], app, Clients(KeywordDecisionClient()), reg)
    assert cands["osoby[0].nip"][0].value == "1111111111"
    assert cands["osoby[1].nip"][0].value == "2222222222"
    assert cands["osoby[0].nip"][0].instance == "osoby[0]"


def test_llm_list_items_follow_segment_order(tmp_path):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load
    from odwolania2json.llm.decision import KeywordDecisionClient
    from odwolania2json.models import Clients
    from odwolania2json.registry import load

    from .pdf_factory import text_pdf
    from .test_pipeline import FakeLLM
    from .test_registry import make_config, mutate

    def doctype(t):
        t["segments"]["strony"] = {"start": r"(?m)^Zamawiajacy:", "split": r"(?m)^\d+\)"}
        t["lists"]["osoby[]"]["segment"] = "strony"
        t["fields"].append({"path": "osoby[].nip", "type": "nip", "description": "NIP osoby."})

    app, reg = load(make_config(tmp_path, doctype=mutate(doctype)))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf([TEXT]))
    doc = ingest_load(pdf, tmp_path, app, None)
    # LLM podaje elementy w odwrotnej kolejności niż dokument
    llm = FakeLLM({"osoby": [{"nip": "2222222222"}, {"nip": "1111111111"}]})
    cands = extract(
        doc, reg.types["zaswiadczenie"], app, Clients(KeywordDecisionClient(), llm), reg
    )
    assert [c.value for c in cands["osoby[0].nip"] if c.method == "llm"] == ["1111111111"]
    assert [c.value for c in cands["osoby[1].nip"] if c.method == "llm"] == ["2222222222"]


def test_alignment_keeps_items_it_cannot_place(tmp_path):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load
    from odwolania2json.llm.decision import KeywordDecisionClient
    from odwolania2json.models import Clients
    from odwolania2json.registry import load

    from .pdf_factory import text_pdf
    from .test_pipeline import FakeLLM
    from .test_registry import make_config, mutate

    def doctype(t):
        t["segments"]["strony"] = {"start": r"(?m)^Zamawiajacy:", "split": r"(?m)^\d+\)"}
        t["lists"]["osoby[]"]["segment"] = "strony"
        t["fields"].append({"path": "osoby[].nip", "type": "nip", "description": "NIP osoby."})

    app, reg = load(make_config(tmp_path, doctype=mutate(doctype)))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf([TEXT]))
    doc = ingest_load(pdf, tmp_path, app, None)
    # drugi element ma tylko krótką wartość, więc nie wiadomo, gdzie go przypisać: bez zmian
    llm = FakeLLM({"osoby": [{"nip": "2222222222"}, {"imie_nazwisko": "Ab"}]})
    cands = extract(
        doc, reg.types["zaswiadczenie"], app, Clients(KeywordDecisionClient(), llm), reg
    )
    assert [c.raw for c in cands["osoby[0].nip"] if c.method == "llm"] == ["2222222222"]
