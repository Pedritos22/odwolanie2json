"""Walidator configu (README 6.3): każda reguła ma przypadek negatywny.

Testy używają sztucznego typu spoza domeny, żeby pokazać, że rejestr jest generyczny.
"""

import copy
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from odwolania2json.models import ClassificationSpec
from odwolania2json.registry import ConfigError, expand_macros, list_prefixes, load, parse_path

from .conftest import CONFIG_DIR

BASE_TYPE: dict[str, Any] = {
    "id": "zaswiadczenie",
    "version": 1,
    "label": "Zaświadczenie testowe",
    "classification": {"description": "Typ testowy spoza domeny.", "keywords": ["zaświadczenie"]},
    "segments": {"naglowek": {"start": "(?m)^Nagłówek", "end": "(?m)^Koniec"}},
    "lists": {"osoby[]": {"min_items": 1}, "osoby[].telefony[]": {"min_items": 0}},
    "fields": [
        {
            "path": "dokument.numer",
            "type": "string",
            "description": "Numer dokumentu.",
            "segment": "naglowek",
            "methods": [{"regex": r"Nr (?P<v>{{NR}})"}, "llm"],
        },
        {
            "path": "dokument.rodzaj_id",
            "type": "int",
            "dictionary": "rodzaje",
            "methods": [{"choice": {"question": "Jaki to rodzaj dokumentu?"}}],
        },
        {
            "path": "dokument.rodzaj_opis",
            "type": "string",
            "methods": [{"derived": {"lookup": "rodzaje", "from": "dokument.rodzaj_id"}}],
        },
        {"path": "osoby[].imie_nazwisko", "type": "person_name"},
        {
            "path": "osoby[].czy_glowna",
            "type": "int",
            "options": {1: "tak", 0: "nie"},
            "null_unless": {"min_items": {"list": "osoby[]", "n": 2}},
            "methods": [
                {
                    "derived": {
                        "presence": {"from": "osoby[].imie_nazwisko", "present": 1, "absent": 0}
                    }
                }
            ],
        },
        {"path": "osoby[].telefony[].numer", "type": "string"},
    ],
}
BASE_DICT: dict[str, Any] = {
    "id": "rodzaje",
    "key_type": "int",
    "entries": [{"key": 1, "value": "Rodzaj A"}, {"key": 2, "value": "Rodzaj B"}],
}
BASE_PATTERNS: dict[str, Any] = {"macros": {"NR": r"\d+"}}


def make_config(
    tmp_path: Path, doctype=BASE_TYPE, dictionary=BASE_DICT, patterns=BASE_PATTERNS
) -> Path:
    cfg = tmp_path / "config"
    (cfg / "document_types").mkdir(parents=True)
    (cfg / "dictionaries").mkdir()
    shutil.copy(CONFIG_DIR / "app.yaml", cfg / "app.yaml")
    dump = lambda data, path: path.write_text(yaml.safe_dump(data, allow_unicode=True), "utf-8")  # noqa: E731
    dump(doctype, cfg / "document_types" / "zaswiadczenie.yaml")
    dump(dictionary, cfg / "dictionaries" / "rodzaje.yaml")
    dump(patterns, cfg / "patterns.yaml")
    return cfg


def mutate(fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    t = copy.deepcopy(BASE_TYPE)
    fn(t)
    return t


def field(t: dict[str, Any], path: str) -> dict[str, Any]:
    return next(f for f in t["fields"] if f["path"] == path)


# --- przypadki pozytywne -------------------------------------------------------


def test_base_config_loads_and_builds_skeleton(tmp_path):
    _, reg = load(make_config(tmp_path))
    dt = reg.types["zaswiadczenie"]
    assert dt.skeleton() == {
        "dokument": {"numer": None, "rodzaj_id": None, "rodzaj_opis": None},
        "osoby": [{"imie_nazwisko": None, "czy_glowna": None, "telefony": []}],
    }
    assert dt.skeleton() is not dt.skeleton()  # kopia, nie wspólny obiekt
    assert isinstance(dt.classification, ClassificationSpec)


def test_short_method_forms_are_normalized(tmp_path):
    _, reg = load(make_config(tmp_path))
    f = reg.types["zaswiadczenie"].field("dokument.numer")
    assert [m.kind for m in f.methods] == ["regex", "llm"]
    assert f.methods[0].regex.pattern == r"Nr (?P<v>{{NR}})"
    assert f.methods[0].regex.group == "v"
    assert f.methods[1].llm.when == "fallback"


def test_config_hash_ignores_comments_but_tracks_values(tmp_path):
    cfg = make_config(tmp_path)
    h1 = load(cfg)[1].config_hash
    p = cfg / "document_types" / "zaswiadczenie.yaml"
    p.write_text("# komentarz\n" + p.read_text("utf-8"), "utf-8")
    assert load(cfg)[1].config_hash == h1
    p.write_text(p.read_text("utf-8").replace("version: 1", "version: 2"), "utf-8")
    assert load(cfg)[1].config_hash != h1


def test_path_helpers():
    assert [(p.key, p.is_list) for p in parse_path("a[].b-c.d")] == [
        ("a", True),
        ("b-c", False),
        ("d", False),
    ]
    assert list_prefixes("a[].b[].c") == ("a[]", "a[].b[]")
    assert expand_macros("x{{A}}y", {"A": "<{{B}}>", "B": "1"}) == "x<1>y"


# --- przypadki negatywne -------------------------------------------------------

NEGATIVE: list[tuple[str, Callable[[dict[str, Any]], None], str]] = [
    ("unknown_type", lambda t: field(t, "dokument.numer").update(type="liczba"), "nieznany typ"),
    (
        "bad_path",
        lambda t: field(t, "dokument.numer").update(path="dokument..numer"),
        "niepoprawna ścieżka",
    ),
    (
        "duplicate_path",
        lambda t: t["fields"].append(copy.deepcopy(t["fields"][0])),
        "powtórzone pole",
    ),
    ("non_contiguous", lambda t: t["fields"].append(t["fields"].pop(1)), "muszą stać obok siebie"),
    ("list_without_entry", lambda t: t["lists"].pop("osoby[]"), "nie ma wpisu w 'lists'"),
    ("unused_list_entry", lambda t: t["lists"].update({"inne[]": {}}), "żadne pole nie należy"),
    (
        "min_gt_max",
        lambda t: t["lists"]["osoby[]"].update(min_items=3, max_items=1),
        "min_items > max_items",
    ),
    (
        "scalar_list",
        lambda t: t["fields"].append({"path": "tagi[]", "type": "string"}),
        "lista wartości prostych",
    ),
    (
        "leaf_then_object",
        lambda t: t["fields"].insert(1, {"path": "dokument.numer.czesc", "type": "string"}),
        "raz jest liściem/listą, raz obiektem",
    ),
    (
        "object_then_leaf",
        lambda t: t["fields"].insert(0, {"path": "dokument.numer.czesc", "type": "string"}),
        "ścieżka już istnieje albo jest obiektem",
    ),
    (
        "enum_without_options",
        lambda t: field(t, "osoby[].imie_nazwisko").update(type="enum"),
        "typ enum wymaga",
    ),
    (
        "options_key_type",
        lambda t: field(t, "osoby[].czy_glowna").update(options={"tak": "a", "nie": "b"}),
        "klucze options",
    ),
    (
        "dictionary_key_type",
        lambda t: field(t, "dokument.rodzaj_id").update(type="string"),
        "nie pasują do typu",
    ),
    (
        "unknown_dictionary",
        lambda t: field(t, "dokument.rodzaj_id").update(dictionary="brak"),
        "nieznany słownik",
    ),
    (
        "regex_without_group",
        lambda t: field(t, "dokument.numer").update(methods=[{"regex": r"Nr \d+"}]),
        "nie ma grupy nazwanej",
    ),
    (
        "invalid_regex",
        lambda t: field(t, "dokument.numer").update(methods=[{"regex": "(?P<v>["}]),
        "niepoprawny regex",
    ),
    (
        "unknown_macro",
        lambda t: field(t, "dokument.numer").update(methods=[{"regex": "(?P<v>{{BRAK}})"}]),
        "nieznane makro",
    ),
    (
        "choice_without_options",
        lambda t: field(t, "dokument.rodzaj_id").pop("dictionary"),
        "choice wymaga options albo dictionary",
    ),
    (
        "lookup_with_other_method",
        lambda t: field(t, "dokument.rodzaj_opis")["methods"].append("llm"),
        "nie może mieć innych metod",
    ),
    (
        "derived_unknown_source",
        lambda t: field(t, "dokument.rodzaj_opis")["methods"][0]["derived"].update(
            {"from": "dokument.brak"}
        ),
        "nieznane pole źródłowe",
    ),
    (
        "derived_other_list",
        lambda t: t["fields"].insert(
            3,
            {
                "path": "dokument.ma_osoby",
                "type": "int",
                "methods": [{"derived": {"presence": {"from": "osoby[].imie_nazwisko"}}}],
            },
        ),
        "leży w innej liście",
    ),
    (
        "derived_cycle",
        lambda t: field(t, "osoby[].imie_nazwisko").update(
            methods=[{"derived": {"presence": {"from": "osoby[].czy_glowna"}}}]
        ),
        "cykl zależności",
    ),
    (
        "unknown_segment",
        lambda t: field(t, "dokument.numer").update(segment="brak"),
        "nieznany segment",
    ),
    ("within_cycle", lambda t: t["segments"]["naglowek"].update(within="naglowek"), "cykl"),
    (
        "llm_without_description",
        lambda t: field(t, "dokument.numer").pop("description"),
        "wymaga description",
    ),
    (
        "null_unless_unknown_list",
        lambda t: field(t, "osoby[].czy_glowna")["null_unless"]["min_items"].update(list="x[]"),
        "nieznana lista",
    ),
    (
        "typo_key",
        lambda t: field(t, "dokument.numer").update(methdos=[]),
        "Extra inputs are not permitted",
    ),
    (
        "bad_method_short_form",
        lambda t: field(t, "dokument.numer").update(methods=["regex"]),
        "nieznana metoda",
    ),
    (
        "two_method_keys",
        lambda t: field(t, "dokument.numer").update(methods=[{"llm": {}, "regex": "(?P<v>x)"}]),
        "dokładnie jednego klucza",
    ),
    (
        "choice_override_unknown_option",
        lambda t: field(t, "dokument.rodzaj_id")["methods"][0]["choice"].update(
            override={"context": {"regex": "Osoby:.*"}, "options": [3]}
        ),
        "spoza opcji pola",
    ),
    (
        "choice_empty_context_list",
        lambda t: field(t, "dokument.rodzaj_id")["methods"][0]["choice"].update(context=[]),
        "pusta lista",
    ),
    (
        "choice_context_list_unknown_segment",
        lambda t: field(t, "dokument.rodzaj_id")["methods"][0]["choice"].update(
            context=[{"regex": "Osoby:.*"}, {"segment": "brak"}]
        ),
        "nieznany segment",
    ),
    (
        "choice_override_bad_regex",
        lambda t: field(t, "dokument.rodzaj_id")["methods"][0]["choice"].update(
            override={"context": {"regex": "(["}, "options": [1]}
        ),
        "choice.override.context.regex",
    ),
    ("bad_id", lambda t: t.update(id="Zaswiadczenie"), "id"),
    ("bad_pages", lambda t: t.update(text={"pages": [3, 1]}), "niepoprawny zakres stron"),
]


@pytest.mark.parametrize(
    ("mutation", "expected"), [(m, e) for _, m, e in NEGATIVE], ids=[n for n, _, _ in NEGATIVE]
)
def test_invalid_config_is_rejected(tmp_path, mutation, expected):
    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path, doctype=mutate(mutation)))
    assert any(expected in err for err in exc.value.errors), exc.value.errors


def test_all_errors_are_reported_at_once(tmp_path):
    def two_errors(t):
        field(t, "dokument.numer").update(type="liczba")
        field(t, "dokument.rodzaj_id").update(dictionary="brak")

    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path, doctype=mutate(two_errors)))
    assert len(exc.value.errors) >= 2


def test_duplicate_yaml_key_is_rejected(tmp_path):
    cfg = make_config(tmp_path)
    p = cfg / "document_types" / "zaswiadczenie.yaml"
    p.write_text(p.read_text("utf-8") + "version: 2\n", "utf-8")
    with pytest.raises(ConfigError, match="powtórzony klucz"):
        load(cfg)


def test_dictionary_rules(tmp_path):
    bad = copy.deepcopy(BASE_DICT)
    bad["entries"].append({"key": "3", "value": "Rodzaj A"})
    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path, dictionary=bad))
    msgs = " | ".join(exc.value.errors)
    assert "nie jest typu int" in msgs and "powtórzone wartości" in msgs


def test_ocr_endpoint_backend_requires_url_and_model(tmp_path):
    cfg = make_config(tmp_path)
    app = yaml.safe_load((cfg / "app.yaml").read_text("utf-8"))
    app["ocr"].update(enabled=True, backend="endpoint")
    app["ocr"]["endpoint"]["base_url"] = None
    (cfg / "app.yaml").write_text(yaml.safe_dump(app, allow_unicode=True), "utf-8")
    with pytest.raises(ConfigError) as exc:
        load(cfg)
    assert any("endpoint wymaga ocr.endpoint.base_url" in e for e in exc.value.errors)


def test_ocr_tesseract_download_requires_checksum(tmp_path):
    cfg = make_config(tmp_path)
    app = yaml.safe_load((cfg / "app.yaml").read_text("utf-8"))
    app["ocr"]["tesseract"]["data_sha256"] = None
    (cfg / "app.yaml").write_text(yaml.safe_dump(app, allow_unicode=True), "utf-8")
    with pytest.raises(ConfigError) as exc:
        load(cfg)
    assert any("data_url wymaga data_sha256" in e for e in exc.value.errors)


def test_ocr_thresholds_are_validated(tmp_path):
    cfg = make_config(tmp_path)
    app = yaml.safe_load((cfg / "app.yaml").read_text("utf-8"))
    app["ocr"].update(scan_image_coverage=1.5, scanned_page_policy="zawsze", backend="paddle")
    (cfg / "app.yaml").write_text(yaml.safe_dump(app, allow_unicode=True), "utf-8")
    with pytest.raises(ConfigError) as exc:
        load(cfg)
    msgs = " | ".join(exc.value.errors)
    assert "scan_image_coverage" in msgs and "scanned_page_policy" in msgs and "backend" in msgs


def test_null_unless_needs_exactly_one_rule_and_known_field(tmp_path):
    both = mutate(
        lambda t: field(t, "osoby[].czy_glowna").update(
            null_unless={
                "min_items": {"list": "osoby[]", "n": 2},
                "equals": {"field": "osoby[].imie_nazwisko", "value": "x"},
            }
        )
    )
    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path, doctype=both))
    assert any("dokładnie jednego z: min_items, equals" in e for e in exc.value.errors)
    unknown = mutate(
        lambda t: field(t, "osoby[].czy_glowna").update(
            null_unless={"equals": {"field": "osoby[].brak", "value": 1}}
        )
    )
    with pytest.raises(ConfigError) as exc:
        load(make_config(tmp_path / "b", doctype=unknown))
    assert any("nieznane pole 'osoby[].brak'" in e for e in exc.value.errors)
