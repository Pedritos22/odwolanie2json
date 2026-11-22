"""Reguły typu i tytuł przelewu z prawdziwego configu (README 6.2): przypadki z danych publicznych."""

from __future__ import annotations

import re

import pytest

from odwolania2json.classify import excluded_types
from odwolania2json.registry import expand_macros
from odwolania2json.registry import load as load_real

from .conftest import CONFIG_DIR

_, REG = load_real(CONFIG_DIR)

POWER = """Warszawa, 19.10.2026 r.
PEŁNOMOCNICTWO
Działając w imieniu Centrum Medyczne Enel-Med spółki akcyjnej z siedzibą w Warszawie niniejszym
udzielam pełnomocnictwa radcy prawnemu Katarzynie Zadykowicz do reprezentowania Spółki."""

TRANSFER_MASKED = """Potwierdzenie wykonania operacji
Data księgowania 2026-10-19
Kwota -7 500,00 PLN
Odbiorca Urząd Zamówień Publicznych
Na rachunek **** **** 0000"""

TRANSFER_PLAIN = """Bank potwierdza, że w dniu 07.06.2026 z rachunku nr PL00880509913633331687549357 wykonano
przelew krajowy w kwocie 34,00 na rachunek nr PL70953449300090369058127127."""

RESPONSE = """Kraków, 14 kwietnia 2026 r.
Krajowa Izba Odwoławcza
Sygn. akt: KIO 1234/26
Zamawiający: Gmina Olszanka Górna
Odwołujący: Brovan Technologie Sp. z o.o.
ODPOWIEDŹ ZAMAWIAJĄCEGO NA ODWOŁANIE
W odpowiedzi na odwołanie wnoszę o oddalenie odwołania w całości."""


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        (POWER, "pelnomocnictwo"),
        (TRANSFER_MASKED, "przelew"),  # rachunek zamaskowany: wystarcza nagłówek potwierdzenia
        (TRANSFER_PLAIN, "przelew"),  # kwota w odmianie („w kwocie”), bez waluty
    ],
)
def test_positive_keeps_its_type(text, kept):
    assert kept not in excluded_types(text, REG)


def test_response_to_appeal_excludes_every_type():
    assert set(excluded_types(RESPONSE, REG)) == set(REG.types)


def _title_regex():
    f = next(f for f in REG.types["przelew"].fields if f.path == "przelew_bankowy.tytul")
    return expand_macros(f.methods[0].regex.pattern, REG.macros)


def test_transfer_title_stops_at_operation_kind():
    text = (
        "Z rachunku 53116022020000000236544244\n"
        "Tytuł operacji wpis od odwołania Centrum MedyczneEnel-Med S.A. w\n"
        "postęp. Zarząd Pałacu Kultury i Nauki sp. z o.o., 312/2026\n"
        "Rodzaj operacji PRZELEW NATYCHMIASTOWY WYCHODZĄCY\n"
        "Identyfikator transakcji/EndToEndId 00011602202000254336893\n"
    )
    m = re.search(_title_regex(), text)
    assert m is not None
    assert " ".join(m.group("v").split()) == (
        "wpis od odwołania Centrum MedyczneEnel-Med S.A. w postęp. Zarząd Pałacu Kultury i Nauki "
        "sp. z o.o., 312/2026"
    )


def _field_regex(type_id: str, path: str) -> str:
    f = next(f for f in REG.types[type_id].fields if f.path == path)
    return expand_macros(f.methods[0].regex.pattern, REG.macros)


APPEAL_TWO_REPS = """Zamawiający:
Samodzielny Publiczny Zespół Zakładów Opieki Zdrowotnej w Sierpcu
e-mail: przetargi@szpital.example
Odwołujący:
Edenred Polska sp. z o.o.
KRS: 0000116438, NIP: 6641003662
reprezentowany przez:
Katarzynę Buchowiecką
e-mail: k.buchowiecka@example.com
Katarzynę Baran
e-mail: k.baran@kancelaria.example
⎯ adres siedziby pełnomocnika: adw. Katarzyna Baran, Kancelaria Adwokacka"""


def test_first_representative_and_her_email():
    from odwolania2json.normalize.values import normalize

    name = re.search(
        _field_regex("odwolanie", "Odwolujacy[].pelnomocnik.imie_nazwisko"), APPEAL_TWO_REPS
    )
    mail = re.search(_field_regex("odwolanie", "Odwolujacy[].pelnomocnik.mail"), APPEAL_TWO_REPS)
    assert normalize("person_name", name.group("v")) == "Katarzyna Buchowiecka"
    assert mail.group("v") == "k.buchowiecka@example.com"


def test_representative_of_the_contracting_authority_is_ignored():
    text = (
        "Zamawiający:\nGmina X\nreprezentowana przez: Jan Kowalski\nOdwołujący:\nFirma sp. z o.o.\n"
    )
    assert (
        re.search(_field_regex("odwolanie", "Odwolujacy[].pelnomocnik.imie_nazwisko"), text) is None
    )
