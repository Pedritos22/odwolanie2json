"""Reguły ogólne z analizy błędów na niestrojonych danych (skany UZP, fresh, blind; README 8.5).

Każda reguła jest sprawdzona na referencjach strojonych zbiorów: nie zmienia żadnej poprawnej wartości.
"""

from __future__ import annotations

import re

import pytest

from odwolania2json.extract import _drop_foreign
from odwolania2json.extract.segments import find_segments
from odwolania2json.models import Candidate
from odwolania2json.normalize.grounding import TextIndex, complete_account, grounded, labelled
from odwolania2json.normalize.values import normalize
from odwolania2json.registry import expand_macros
from odwolania2json.registry import load as load_real

from .conftest import CONFIG_DIR

_, REG = load_real(CONFIG_DIR)
APPEAL = REG.types["odwolanie"]


def _field(dt, path):
    return next(f for f in dt.fields if f.path == path)


def _regexes(dt, path):
    return [
        re.compile(expand_macros(m.regex.pattern, REG.macros), re.MULTILINE)
        for m in _field(dt, path).methods
        if m.regex is not None
    ]


# --- numer transakcji tylko przy etykiecie ------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value", "ok"),
    [
        ("Nr transakcji w ING Banku Śląskim S.A.: 64001200129 Data", "64001200129", True),
        (
            "Identyfikator transakcji/EndToEndId 00011602202000238228398",
            "00011602202000238228398",
            True,
        ),
        ("Referencje banku 4790827607703106", "4790827607703106", True),
        ("NUMER REFERENCYJNY 2026.07.07/60185/2", "2026.07.07/60185/2", True),
        # nazwa pliku wydruku i fragment tytułu (skany UZP 0004, 0009, 0003): bez etykiety
        (
            "Strona 1/1\npkr_trans_details_20260603_319174",
            "pkr_trans_details_20260603_319174",
            False,
        ),
        ("Tytuł: WPIS OD ODWOŁANIA ZAM. PN/58/2026/DOS", "PN/58/2026/DOS", False),
    ],
)
def test_transaction_id_needs_label(text, value, ok):
    assert labelled(TextIndex(text), "ref_id", value) is ok


# --- numer strony tylko w bloku drugiej strony ------------------------------------------------------

BUDIMEX = """Warszawa, dnia 9 września 2026 r.
Zamawiający: Samodzielny Publiczny Zakład Opieki Zdrowotnej w Zaborze
ul. Zamkowa 1, 66-003 Zabór
NIP: 973-05-88-281, KRS: 0000004995
Odwołujący: Budimex S.A.
ul. Siedmiogrodzka 9, 01-204 Warszawa
KRS: 0000001764
ODWOŁANIE
"""


def _cand(value, notes=()):
    return Candidate(value=value, raw=value, method="llm", page=None, valid=True, notes=notes)


def test_party_number_from_other_block_is_rejected():
    spans = find_segments(APPEAL.spec.segments, BUDIMEX, REG.macros)
    cands = {
        "Odwolujacy[0].nip": [_cand("9730588281")],  # NIP Zamawiającego
        "Odwolujacy[0].krs": [_cand("0000001764")],
        "Zamawiajacy[0].nip": [_cand("9730588281")],
    }
    _drop_foreign(cands, APPEAL, spans, BUDIMEX)
    assert not cands["Odwolujacy[0].nip"][0].valid
    assert cands["Odwolujacy[0].krs"][0].valid
    assert cands["Zamawiajacy[0].nip"][0].valid


def test_party_rule_off_when_own_block_missing():
    # OCR zgubił „Zamawiający:” (skan UZP 0009): blok Odwołującego obejmuje dane Zamawiającego
    text = "Odwołujący:\nAsterion Sp. z o.o.\nNIP: 9994295420\n\nMOSiR w Olszanowie\nNIP: 9991408384\nODWOŁANIE\n"
    spans = find_segments(APPEAL.spec.segments, text, REG.macros)
    cands = {"Zamawiajacy[0].nip": [_cand("9991408384")]}
    _drop_foreign(cands, APPEAL, spans, text)
    assert cands["Zamawiajacy[0].nip"][0].valid


# --- numer TED w formacie eForms na dalszych stronach ----------------------------------------------


def test_eforms_ted_number_on_later_pages():
    text = (
        "IV. DATA PUBLIKACJI OGŁOSZENIA O ZAMÓWIENIU ORAZ SWZ\nOgłoszenie o zamówieniu opublikowano w "
        "Dzienniku Urzędowym Unii Europejskiej pod numerem 350229-2026, \nOJ S 98/2026 22/05/2026"
    )
    hits = [
        m.group("v")
        for rx in _regexes(APPEAL, "ZamowieniePubliczne.numer_ted")
        for m in [rx.search(text)]
        if m
    ]
    assert normalize("ted_number", hits[-1]) == "350229-2026"


# --- nagłówek bez przecinka i znak postępowania ----------------------------------------------------


def test_header_date_without_comma():
    text = "Łódź 05.06.2026r.\n\nPrezes Krajowej Izby Odwoławczej"
    (date_rx,) = _regexes(APPEAL, "OdwolanieKIO.data")
    (place_rx,) = _regexes(APPEAL, "OdwolanieKIO.miejscowosc")
    assert normalize("date", date_rx.search(text).group("v")) == "2026-06-05"
    assert place_rx.search(text).group("v") == "Łódź"


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Dotyczy postępowania, znak sprawy: ZP/ 134/2026, pn. „Dostawa”", "ZP/134/2026"),
        ("nr ref.: RIZ.271.8.2026/P (dalej: „Postępowanie”)", "RIZ.271.8.2026/P"),
        ("Numer postępowania: IŻ.272.6.2026.PK\n", "IŻ.272.6.2026.PK"),
    ],
)
def test_case_number_after_label(text, want):
    (rx,) = _regexes(APPEAL, "ZamowieniePubliczne.numer_postepowania")
    assert normalize("case_number", rx.search(text).group("v")) == want


def test_case_number_squeezes_separators_and_stays_grounded():
    assert normalize("case_number", "WID. 271.24.2026") == "WID.271.24.2026"
    assert normalize("case_number", "ZP 7/2026") == "ZP 7/2026"
    assert grounded(
        TextIndex("znak sprawy WID. 271.24.2026 (ogłoszenie"), "case_number", "WID.271.24.2026"
    )


# --- obcięty rachunek uzupełniony z tekstu ----------------------------------------------------------


def test_truncated_account_completed_only_when_unique():
    text = "Z rachunku PL62 1020 1068 0000 1802 0367 7499\nNa rachunek 60 1010 1010 0081 3622 3100 0000"
    assert (
        complete_account(TextIndex(text), "1020 1068 0000 1802 0367 7499")
        == "62102010680000180203677499"
    )
    # fragment wspólny dla obu rachunków: nie zgadujemy
    two = (
        "Z rachunku 60 1010 1010 0081 3622 3100 0001\nNa rachunek 60 1010 1010 0081 3622 3100 0000"
    )
    assert complete_account(TextIndex(two), "1010 1010 0081 3622") is None
    assert complete_account(TextIndex(text), "1802 0367") is None  # za mało cyfr
