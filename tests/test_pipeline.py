"""Przebieg end-to-end na sztucznym typie spoza domeny i udawanym LLM (README 4, 5)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from odwolania2json import pipeline
from odwolania2json.extract.schema import llm_schema
from odwolania2json.llm.decision import KeywordDecisionClient
from odwolania2json.models import Clients, LLMResponse, LLMUnavailable
from odwolania2json.registry import load

from .pdf_factory import text_pdf
from .test_registry import make_config, mutate

TEXT = [
    "Zaswiadczenie testowe Nr 17",
    "Naglowek",
    "Osoby: Jan Kowalski, Anna Nowak",
    "Koniec",
]


def _doctype(t: dict[str, Any]) -> None:
    t["classification"].update(keywords=["zaswiadczenie testowe"])
    # segment pola dokument.numer musi obejmować „Nr 17” (PDF testowy nie zapisze „ł”)
    t["segments"]["naglowek"]["start"] = "(?m)^Zaswiadczenie"


DOCTYPE = mutate(_doctype)


class FakeLLM:
    name = "fake-llm"

    def __init__(self, data: dict[str, Any] | None = None, fail: bool = False):
        self.data, self.fail, self.calls = data or {}, fail, []

    def complete_json(self, system: str, user: str, schema: dict | None = None) -> LLMResponse:
        self.calls.append((system, user, schema))
        if self.fail:
            raise LLMUnavailable("endpoint nie działa")
        return LLMResponse(self.data, {}, cached=False)


def setup(tmp_path, llm_data: dict[str, Any] | None = None, fail: bool = False):
    cfg_dir = make_config(tmp_path, doctype=DOCTYPE)
    app, reg = load(cfg_dir)
    app = app.model_copy(update={"ocr": app.ocr.model_copy(update={"enabled": False})})
    inp = tmp_path / "input" / "sprawa"
    inp.mkdir(parents=True)
    (inp / "a81c").write_bytes(text_pdf(["\n".join(TEXT)]))  # bez rozszerzenia (Q5)
    (inp / "inny.pdf").write_bytes(text_pdf(["Zupelnie inny dokument o pogodzie."]))
    (inp / ".DS_Store").write_bytes(b"x")
    llm = FakeLLM(llm_data, fail)
    clients = Clients(decision=KeywordDecisionClient(none_weight=0.5), llm=llm)
    return app, reg, clients, llm, tmp_path / "input", tmp_path / "output"


def test_schema_covers_fields_without_methods(tmp_path):
    _, reg = load(make_config(tmp_path))
    schema = llm_schema(reg.types["zaswiadczenie"], reg)
    assert schema is not None and set(schema["required"]) == {"dokument", "osoby"}
    assert set(schema["properties"]["dokument"]["properties"]) == {
        "numer"
    }  # choice i derived poza LLM
    person = schema["properties"]["osoby"]["items"]["properties"]
    assert set(person) == {"imie_nazwisko", "telefony"}


def test_end_to_end_with_llm(tmp_path):
    llm_data = {
        "dokument": {"numer": "17"},
        "osoby": [
            {"imie_nazwisko": "Jan Kowalski", "telefony": []},
            {"imie_nazwisko": "Zmyślony Człowiek", "telefony": []},
        ],
    }
    app, reg, clients, llm, inp, out = setup(tmp_path, llm_data)
    summary = pipeline.run(inp, out, app, reg, clients, trace_root=tmp_path / "traces")
    by_input = {s.input: s for s in summary.files}
    assert set(by_input) == {"sprawa/a81c", "sprawa/inny.pdf"}  # bez plików ukrytych
    assert by_input["sprawa/a81c"].status == "matched"
    assert by_input["sprawa/inny.pdf"].status == "no_type_match"
    assert (out / "sprawa" / "inny.json").read_text("utf-8") == "{}\n"
    result = json.loads((out / "sprawa" / "a81c.json").read_text("utf-8"))
    assert list(result) == list(reg.types["zaswiadczenie"].skeleton())  # kolejność kluczy
    assert result["dokument"]["numer"] == "17"
    assert result["dokument"]["rodzaj_opis"] is None  # brak źródła słownika
    assert [o["imie_nazwisko"] for o in result["osoby"]] == ["Jan Kowalski"]  # Z2
    assert result["osoby"][0]["czy_glowna"] is None  # null_unless: tylko jedna osoba
    assert (tmp_path / "traces" / "sprawa" / "a81c.trace.json").exists()
    assert "a81c" not in llm.calls[0][1]  # nazwa pliku nie trafia do promptu (Z1)


def test_end_to_end_without_api_keeps_full_structure(tmp_path):
    app, reg, clients, _, inp, out = setup(tmp_path, fail=True)
    pipeline.run(inp, out, app, reg, clients)
    result = json.loads((out / "sprawa" / "a81c.json").read_text("utf-8"))
    assert list(result) == list(reg.types["zaswiadczenie"].skeleton())


def test_regex_method_wins_over_llm(tmp_path):
    cfg_dir = make_config(tmp_path, doctype=DOCTYPE)
    app, reg = load(cfg_dir)
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load

    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf(["\n".join(TEXT)]))
    doc = ingest_load(pdf, tmp_path, app, None)
    clients = Clients(KeywordDecisionClient(), FakeLLM({"dokument": {"numer": "99"}}))
    cands = extract(doc, reg.types["zaswiadczenie"], app, clients, reg)["dokument.numer"]
    assert [c.method for c in cands] == ["regex", "llm"]
    assert cands[0].value == "17" and cands[0].valid
    assert not cands[1].valid  # „99” nie występuje w tekście


def test_output_names_follow_readme():
    from pathlib import Path

    root = Path("/in")
    files = [root / "c/x.pdf", root / "c/x.PDF", root / "c/a.b.pdf", root / "c/bez"]
    names = {p.name: n.as_posix() for p, n in pipeline.output_names(files, root).items()}
    assert names == {
        "x.pdf": "c/x.json",
        "x.PDF": "c/x.PDF.json",
        "a.b.pdf": "c/a.b.json",
        "bez": "c/bez.json",
    }


def test_null_unless_equals_uses_same_list_instance(tmp_path):
    from odwolania2json.models import Candidate, Document
    from odwolania2json.normalize import resolve

    doctype = mutate(
        lambda t: next(f for f in t["fields"] if f["path"] == "osoby[].czy_glowna").update(
            null_unless={"equals": {"field": "osoby[].imie_nazwisko", "value": "Jan Kowalski"}},
            methods=["llm"],
            description="Czy osoba jest główna.",
        )
    )
    _, reg = load(make_config(tmp_path, doctype=doctype))
    ok = lambda v: [Candidate(v, str(v), "llm", None, True, ())]  # noqa: E731
    cands = {
        "osoby[0].imie_nazwisko": ok("Jan Kowalski"),
        "osoby[0].czy_glowna": ok(1),
        "osoby[1].imie_nazwisko": ok("Anna Nowak"),
        "osoby[1].czy_glowna": ok(1),
    }
    doc = Document(tmp_path, tmp_path, "", "application/pdf", [], frozenset())
    values = {r.path: r.value for r in resolve(cands, reg.types["zaswiadczenie"], doc)}
    assert values["osoby[0].czy_glowna"] == 1 and values["osoby[1].czy_glowna"] is None


class FixedDecision:
    name = "fixed"

    def __init__(self, pick: str):
        self.pick, self.contexts = pick, []

    def choose(self, text, question, options):
        self.contexts.append(text)
        return {o.id: 1.0 if o.id == self.pick else 0.0 for o in options}


def test_choice_method_uses_dictionary_and_context(tmp_path):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load

    doctype = mutate(
        lambda t: next(f for f in t["fields"] if f["path"] == "dokument.rodzaj_id").update(
            methods=[
                {"choice": {"question": "Jaki rodzaj?", "context": {"regex": "(?m)^Osoby:.*$"}}}
            ]
        )
    )
    _, reg = load(make_config(tmp_path, doctype=doctype))
    app, _ = load(make_config(tmp_path / "app"))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf(["\n".join(TEXT)]))
    doc = ingest_load(pdf, tmp_path, app, None)
    decision = FixedDecision("2")
    cands = extract(doc, reg.types["zaswiadczenie"], app, Clients(decision, None), reg)
    chosen = cands["dokument.rodzaj_id"][0]
    assert (chosen.method, chosen.value, chosen.confidence) == ("choice", 2, 1.0)
    assert cands["dokument.rodzaj_opis"][0].value == "Rodzaj B"  # derived ze słownika
    assert decision.contexts == ["Osoby: Jan Kowalski, Anna Nowak"]


def test_none_wins_only_with_a_clear_margin(tmp_path):
    from odwolania2json.classify import classify
    from odwolania2json.models import Document, Page

    app, reg = load(make_config(tmp_path, doctype=DOCTYPE))
    doc = Document(
        tmp_path,
        tmp_path,
        "",
        "application/pdf",
        [Page(0, "tekst", "text_layer", None)],
        frozenset(),
    )

    class Scores:
        name = "stałe"

        def __init__(self, p_type, p_none):
            self.p = {"zaswiadczenie": p_type, "__none__": p_none}

        def choose(self, text, question, options):
            return self.p

    assert classify(doc, reg, app, Scores(0.41, 0.48)).type_id == "zaswiadczenie"  # remis
    assert classify(doc, reg, app, Scores(0.05, 0.90)).type_id is None


def test_type_rules_exclude_a_type_and_rescale_the_rest(tmp_path):
    from odwolania2json.classify import apply_exclusions, classify
    from odwolania2json.models import Document, Page

    def rules(t):
        _doctype(t)
        t["classification"]["require_any"] = ["(?m)^Zaswiadczenie"]
        t["classification"]["reject_if"] = [r"\ASygn\. akt"]

    app, reg = load(make_config(tmp_path, doctype=mutate(rules)))

    def doc(text):
        return Document(
            tmp_path, tmp_path, "", "application/pdf", [Page(0, text, "text_layer", None)],
            frozenset(),
        )  # fmt: skip

    class Prefers:  # model mocno za typem, „żaden” daleko w tyle
        name = "stałe"

        def choose(self, text, question, options):
            return {"zaswiadczenie": 0.7, "__none__": 0.3}

    assert classify(doc("Zaswiadczenie testowe Nr 17"), reg, app, Prefers()).type_id == (
        "zaswiadczenie"
    )
    for text in ["Sygn. akt KIO 1/26\nZaswiadczenie testowe", "Pismo bez cech typu"]:
        c = classify(doc(text), reg, app, Prefers())
        assert c.type_id is None and "wykluczone" in c.rationale
    # masa wykluczonego typu nie przechodzi na inny typ
    scores = apply_exclusions({"a": 0.6, "b": 0.1, "__none__": 0.3}, {"a": "reguła"})
    assert scores == pytest.approx({"a": 0.0, "b": 0.25, "__none__": 0.75})


class ByText:
    """Model decyzyjny, który wybiera opcję według fragmentu tekstu: {fragment: (opcja, p)}."""

    name = "wg-tekstu"

    def __init__(self, rules):
        self.rules, self.contexts = rules, []

    def choose(self, text, question, options):
        self.contexts.append(text)
        pick, p = next(v for k, v in self.rules.items() if k in text)
        rest = (1.0 - p) / max(1, len(options) - 1)
        return {o.id: p if o.id == pick else rest for o in options}


def _choice_with(tmp_path, choice: dict[str, Any], rules):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load

    doctype = mutate(
        lambda t: next(f for f in t["fields"] if f["path"] == "dokument.rodzaj_id").update(
            methods=[{"choice": {"question": "Jaki rodzaj?", **choice}}]
        )
    )
    _, reg = load(make_config(tmp_path, doctype=doctype))
    app, _ = load(make_config(tmp_path / "app"))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf(["\n".join(TEXT)]))
    doc = ingest_load(pdf, tmp_path, app, None)
    decision = ByText(rules)
    cands = extract(doc, reg.types["zaswiadczenie"], app, Clients(decision, None), reg)
    return cands["dokument.rodzaj_id"][0], decision.contexts


def test_choice_uses_first_context_found_in_text(tmp_path):
    chosen, seen = _choice_with(
        tmp_path,
        {"context": [{"regex": "Brak takiej linii"}, {"regex": "(?m)^Osoby:.*$"}]},
        {"Osoby": ("2", 0.9)},
    )
    assert (chosen.value, seen) == (2, ["Osoby: Jan Kowalski, Anna Nowak"])


def test_choice_override_wins_only_for_listed_options_with_confidence(tmp_path):
    main = {"context": {"regex": "(?m)^Osoby:.*$"}}
    override = {"context": {"regex": "(?m)^Naglowek$"}, "options": [2]}
    # override wskazuje opcję z listy z dużą pewnością: zastępuje decyzję główną
    chosen, seen = _choice_with(
        tmp_path / "a",
        {**main, "override": override},
        {"Osoby": ("1", 0.9), "Naglowek": ("2", 0.95)},
    )
    assert (chosen.value, seen) == (2, ["Osoby: Jan Kowalski, Anna Nowak", "Naglowek"])
    assert any("override" in n for n in chosen.notes)
    # ta sama opcja, ale pewność poniżej override.min_confidence (0.8): zostaje decyzja główna
    chosen, _ = _choice_with(
        tmp_path / "b",
        {**main, "override": override},
        {"Osoby": ("1", 0.9), "Naglowek": ("2", 0.6)},
    )
    assert chosen.value == 1
    # override wskazuje opcję spoza listy: zostaje decyzja główna
    chosen, _ = _choice_with(
        tmp_path / "c",
        {**main, "override": {**override, "options": [1]}},
        {"Osoby": ("1", 0.9), "Naglowek": ("2", 0.95)},
    )
    assert chosen.value == 1


def test_long_string_prefers_fuller_value_and_rejects_single_words(tmp_path):
    from odwolania2json.models import Candidate, Document
    from odwolania2json.normalize import resolve
    from odwolania2json.registry import load as load_real

    from .conftest import CONFIG_DIR

    _, reg = load_real(CONFIG_DIR)
    dt = reg.types["przelew"]
    path = "przelew_bankowy.tytul"
    short = Candidate("opłata skarbowa w przetargu ZP.1", "x", "regex", None, True, ())
    full = Candidate("opłata skarbowa w przetargu ZP.1 CEN123", "x", "llm", None, True, ())
    doc = Document(tmp_path, tmp_path, "", "application/pdf", [], frozenset())
    assert resolve({path: [short, full]}, dt, doc)[0].value == full.value
    other = Candidate("zupełnie inny tytuł przelewu", "x", "llm", None, True, ())
    assert resolve({path: [short, other]}, dt, doc)[0].value == short.value


# --- niepewność typu (decision.uncertain, README 4.3) ----------------------------


class ByLength:
    """Model decyzyjny: inny rozkład dla pełnego tekstu i dla samego początku (drugi widok)."""

    name = "wg-dlugosci"

    def __init__(self, full, head):
        self.full, self.head = full, head

    def choose(self, text, question, options):
        p = self.full if len(text) > 1500 else self.head
        return {"zaswiadczenie": p[0], "__none__": p[1]}


def _long_doc(tmp_path):
    from odwolania2json.models import Document, Page

    page = Page(0, "Zaswiadczenie testowe " * 120, "text_layer", None)
    return Document(tmp_path, tmp_path, "", "application/pdf", [page], frozenset())


def _with_uncertain(app, **update):
    u = app.decision.uncertain.model_copy(update=update)
    return app.model_copy(update={"decision": app.decision.model_copy(update={"uncertain": u})})


def test_uncertain_near_the_none_boundary(tmp_path):
    from odwolania2json.classify import classify

    app, reg = load(make_config(tmp_path, doctype=DOCTYPE))
    doc = _long_doc(tmp_path)
    sure = classify(doc, reg, app, ByLength((0.90, 0.05), (0.90, 0.05)))
    assert (sure.type_id, sure.uncertain) == ("zaswiadczenie", ())
    close = classify(doc, reg, app, ByLength((0.50, 0.40), (0.50, 0.40)))  # −0.10 > −0.20
    assert close.type_id == "zaswiadczenie"
    assert len(close.uncertain) == 1 and "blisko wygranej" in close.uncertain[0]


def test_uncertain_when_the_beginning_disagrees(tmp_path):
    from odwolania2json.classify import classify

    app, reg = load(make_config(tmp_path, doctype=DOCTYPE))
    cls = classify(_long_doc(tmp_path), reg, app, ByLength((0.90, 0.05), (0.05, 0.90)))
    assert cls.type_id == "zaswiadczenie"
    assert cls.uncertain == ("początek dokumentu wskazuje: żaden z powyższych",)
    # negatyw z innym początkiem też jest niepewny (do ręcznego sprawdzenia, wynik nadal {})
    neg = classify(_long_doc(tmp_path), reg, app, ByLength((0.05, 0.90), (0.90, 0.05)))
    assert neg.type_id is None and neg.uncertain == ("początek dokumentu wskazuje: zaswiadczenie",)


def test_uncertainty_can_be_disabled_and_keywords_are_always_uncertain(tmp_path):
    from odwolania2json.classify import classify

    app, reg = load(make_config(tmp_path, doctype=DOCTYPE))
    off = _with_uncertain(app, enabled=False)
    doc = _long_doc(tmp_path)
    assert classify(doc, reg, off, ByLength((0.50, 0.40), (0.05, 0.90))).uncertain == ()
    kw = classify(doc, reg, app, KeywordDecisionClient())
    assert kw.uncertain == ("decydowały słowa kluczowe, nie model decyzyjny",)
    assert classify(doc, reg, off, KeywordDecisionClient()).uncertain == ()


def test_uncertain_empty_object_policy_writes_empty_json(tmp_path):
    from odwolania2json.__main__ import _line

    app, reg, clients, _, inp, out = setup(tmp_path, {"dokument": {"numer": "17"}})
    strict = _with_uncertain(app, output="empty_object")  # słowa kluczowe → zawsze niepewny
    summary = pipeline.run(inp, out, strict, reg, clients)
    s = next(f for f in summary.files if f.input == "sprawa/a81c")
    assert (s.status, s.type) == ("matched", "zaswiadczenie") and s.uncertain
    assert (out / "sprawa" / "a81c.json").read_text("utf-8") == "{}\n"
    assert "NIEPEWNY" in _line(s, strict) and "({})" in _line(s, strict)
    # ten sam przebieg z best_guess zapisuje JSON typu, a flaga zostaje w podsumowaniu
    summary = pipeline.run(inp, tmp_path / "out2", app, reg, clients)
    s = next(f for f in summary.files if f.input == "sprawa/a81c")
    assert s.uncertain and (tmp_path / "out2" / "sprawa" / "a81c.json").read_text("utf-8") != "{}\n"


def test_cli_flag_turns_uncertainty_off(tmp_path):
    from odwolania2json.__main__ import _uncertainty_overrides

    app, _ = load(make_config(tmp_path, doctype=DOCTYPE))
    assert app.decision.uncertain.enabled
    assert not _uncertainty_overrides(app, None, True).decision.uncertain.enabled
    assert _uncertainty_overrides(app, "empty_object", False).decision.uncertain.output == (
        "empty_object"
    )


def test_regex_value_gives_a_constant_on_match(tmp_path):
    from odwolania2json.extract import extract
    from odwolania2json.ingest import load as ingest_load

    def flag(t):
        _doctype(t)
        t["fields"].insert(
            1,
            {
                "path": "dokument.czy_naglowek",
                "type": "int",
                "options": {1: "jest nagłówek", 0: "brak"},
                "methods": [{"regex": {"pattern": "(?m)^Naglowek$", "value": 1}}],
            },
        )

    cfg_dir = make_config(tmp_path, doctype=mutate(flag))
    app, reg = load(cfg_dir)
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(text_pdf(["\n".join(TEXT)]))
    doc = ingest_load(pdf, tmp_path, app, None)
    cands = extract(doc, reg.types["zaswiadczenie"], app, Clients(KeywordDecisionClient()), reg)
    [c] = cands["dokument.czy_naglowek"]
    assert (c.method, c.value, c.valid) == ("regex", 1, True)


def _two_dates(t: dict[str, Any]) -> None:
    t["fields"][1:1] = [
        {"path": "dokument.data", "type": "date", "description": "Data pisma."},
        {
            "path": "dokument.data_zdarzenia",
            "type": "date",
            "description": "Data zdarzenia.",
            "differs_from": "dokument.data",
            "methods": ["llm", {"regex": r"zdarzenie\s+(?P<v>\d{4}-\d{2}-\d{2})"}],
        },
    ]


def test_methods_follow_config_order_and_differs_from_skips_equal_value(tmp_path):
    from odwolania2json.models import Candidate, Document
    from odwolania2json.normalize import resolve

    _, reg = load(make_config(tmp_path, doctype=mutate(_two_dates)))
    dt = reg.types["zaswiadczenie"]
    doc = Document(tmp_path, tmp_path, "", "application/pdf", [], frozenset())
    c = lambda v, m: Candidate(v, v, m, None, True, ())  # noqa: E731
    pismo = {"dokument.data": [c("2026-10-13", "llm")]}

    # llm stoi przed regex w configu, więc wygrywa, gdy jest inną datą niż data pisma
    cands = {**pismo, "dokument.data_zdarzenia": [c("2026-10-01", "regex"), c("2026-10-08", "llm")]}
    values = {r.path: r for r in resolve(cands, dt, doc)}
    assert values["dokument.data_zdarzenia"].value == "2026-10-08"

    # llm podał datę pisma: odpada z notatką, wygrywa regex
    cands = {**pismo, "dokument.data_zdarzenia": [c("2026-10-01", "regex"), c("2026-10-13", "llm")]}
    values = {r.path: r for r in resolve(cands, dt, doc)}
    assert values["dokument.data_zdarzenia"].value == "2026-10-01"
    rejected = values["dokument.data_zdarzenia"].rejected
    assert any("równa polu dokument.data" in n for r in rejected for n in r.notes)

    # sama data pisma: lepiej null niż błędna wartość
    cands = {**pismo, "dokument.data_zdarzenia": [c("2026-10-13", "llm")]}
    assert {r.path: r.value for r in resolve(cands, dt, doc)}["dokument.data_zdarzenia"] is None


def test_differs_from_needs_a_known_other_field(tmp_path):
    from odwolania2json.registry import ConfigError

    bad = mutate(lambda t: (_two_dates(t), t["fields"][2].update(differs_from="dokument.brak")))
    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path, doctype=bad))
    assert any("differs_from: nieznane pole 'dokument.brak'" in e for e in exc.value.errors)


def test_differs_from_a_list_rejects_any_of_its_values(tmp_path):
    from odwolania2json.models import Candidate, Document
    from odwolania2json.normalize import resolve

    # jak podpisujący ≠ pełnomocnicy[]: inna lista, więc porównanie ze wszystkimi jej elementami
    doctype = mutate(
        lambda t: next(f for f in t["fields"] if f["path"] == "dokument.numer").update(
            differs_from="osoby[].imie_nazwisko"
        )
    )
    _, reg = load(make_config(tmp_path, doctype=doctype))
    ok = lambda v: [Candidate(v, v, "llm", None, True, ())]  # noqa: E731
    cands = {
        "osoby[0].imie_nazwisko": ok("Jan Kowalski"),
        "osoby[1].imie_nazwisko": ok("Anna Nowak"),
        "dokument.numer": [*ok("Anna Nowak"), *ok("17")],  # pierwszy kandydat odpada
    }
    doc = Document(tmp_path, tmp_path, "", "application/pdf", [], frozenset())
    values = {r.path: r.value for r in resolve(cands, reg.types["zaswiadczenie"], doc)}
    assert values["dokument.numer"] == "17"


def test_regex_scope_whole_text_and_all_pages(tmp_path):
    from odwolania2json.extract import _regex_candidates
    from odwolania2json.normalize.grounding import TextIndex

    doctype = mutate(
        lambda t: next(f for f in t["fields"] if f["path"] == "dokument.numer").update(
            methods=[{"regex": {"pattern": r"Nr\s+(?P<v>\d+)", "all_pages": True}}]
        )
    )
    _, reg = load(make_config(tmp_path, doctype=doctype))
    f = next(x for x in reg.types["zaswiadczenie"].fields if x.path == "dokument.numer")
    first = "Strona 1 bez numeru"
    whole = first + "\n\nStrona 5: Nr 42"
    found = _regex_candidates(f, first, reg, TextIndex(first), full=(whole, TextIndex(whole)))
    assert [c.value for c in found] == ["42"] and found[0].span is None
    assert _regex_candidates(f, first, reg, TextIndex(first)) == []  # bez pełnego tekstu nic


def test_accept_if_chooses_the_type_despite_the_model(tmp_path):
    from odwolania2json.classify import classify
    from odwolania2json.models import Document, Page

    def rules(t):
        _doctype(t)
        t["classification"]["accept_if"] = ["(?m)^ZASWIADCZENIE$", r"\bwydaje\b"]
        t["classification"]["reject_if"] = [r"\ASygn\. akt"]

    app, reg = load(make_config(tmp_path, doctype=mutate(rules)))

    def doc(text):
        return Document(
            tmp_path, tmp_path, "", "application/pdf", [Page(0, text, "text_layer", None)],
            frozenset(),
        )  # fmt: skip

    class Doubts:  # model woli „żaden”
        name = "stałe"

        def choose(self, text, question, options):
            return {"zaswiadczenie": 0.2, "__none__": 0.8}

    assert classify(doc("ZASWIADCZENIE\nUrzad wydaje"), reg, app, Doubts()).type_id == (
        "zaswiadczenie"
    )
    assert classify(doc("ZASWIADCZENIE\nbez drugiego dowodu"), reg, app, Doubts()).type_id is None
    # reject_if wygrywa z accept_if
    assert classify(doc("Sygn. akt X\nZASWIADCZENIE\nwydaje"), reg, app, Doubts()).type_id is None
