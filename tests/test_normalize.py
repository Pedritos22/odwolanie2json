"""Normalizatory i zakotwiczenie wartości w tekście (README 3.4, 6.2, Z2)."""

from __future__ import annotations

import pytest

from odwolania2json.normalize.grounding import TextIndex, account_as_written, grounded, labelled
from odwolania2json.normalize.values import checksum_ok, normalize


@pytest.mark.parametrize(
    ("value_type", "raw", "expected"),
    [
        ("date", "Gdańsk, dnia 3 września 2026 roku", "2026-09-03"),
        ("date", "12.05.2026 r.", "2026-05-12"),
        ("date", "2026-03-20", "2026-03-20"),
        ("date", "31.02.2026", None),
        ("date", "w dniu 11.05. 2026 r.", "2026-05-11"),  # spacja z OCR przy kropce
        ("date", "11 .05.2026", "2026-05-11"),
        ("amount", "7 500,00 zł", 7500.0),
        ("amount", "50,00 PLN", 50.0),
        ("amount", "1.234,56", 1234.56),
        ("amount", 200, 200.0),
        ("amount", "-7 500,00 PLN", 7500.0),  # obciążenie rachunku w potwierdzeniu
        ("amount", -17.0, 17.0),
        ("person_name", "DAMIAN BUDZIS", "Damian Budzis"),
        # biernik („reprezentowana przez radcę prawnego Damiana Budzisa”)
        ("person_name", "radcę prawnego Damiana Budzisa", "Damian Budzis"),
        ("person_name", "adw. Katarzynę Buchowiecką", "Katarzyna Buchowiecka"),
        ("person_name", "Macieja Furs", "Maciej Furs"),
        ("person_name", "Marka Wróbla", "Marek Wróbel"),
        ("person_name", "Ewę Krawczyk", "Ewa Krawczyk"),
        # żeński mianownik, który wygląda jak męski biernik: bez zmian
        ("person_name", "Kamila Sikora", "Kamila Sikora"),
        ("person_name", "Jarosława Kowalska", "Jarosława Kowalska"),
        ("person_name", "radca prawny JOANNA PRESZ-KRÓL", "Joanna Presz-Król"),
        ("ref_id", "CEN2604016344389", "CEN2604016344389"),
        ("ref_id", "PB-4822-811457", "PB-4822-811457"),
        ("ref_id", "20260512/123456.", "20260512/123456"),
        ("ref_id", "PRZEZ ZENTRA ENERGIA SP. Z O.O. WS. ODW. DZP.382.PN.20.2026", None),
        ("ref_id", "TXN", None),
        ("nip", "PL 999-928-40-65", "9999284065"),
        ("nip", "123", None),
        ("krs", "123456", "0000123456"),
        ("regon", "999642785", "999642785"),
        ("account_number", "PL 68 4382 2304 9992 2952 6283 4736", "68438223049992295262834736"),
        ("person_name", "adw. Aleksandra Marciniak", "Aleksandra Marciniak"),
        ("person_name", "radca prawny Jan Kowalski,", "Jan Kowalski"),
        ("person_name", "nie podano", None),  # zaślepka LLM zamiast null
        (
            "person_name",
            "Wojciechowi Karwackiemu",
            "Wojciech Karwacki",
        ),  # celownik z pełnomocnictwa
        ("person_name", "Pani Martynie Nyszk", "Martyna Nyszk"),
        ("person_name", "Panu Markowi Dudkowi", "Marek Dudek"),
        ("person_name", "Katarzynie Kowalskiej", "Katarzyna Kowalska"),
        ("person_name", "Marie Dupont", "Marie Dupont"),  # obce imię zostaje
        ("person_name", "malkusz", None),  # jedno słowo z adresu e-mail to nie imię i nazwisko
        (
            "string",
            "Zakup radiotelefonów na lata 2025–2026.",
            "Zakup radiotelefonów na lata 2025–2026",
        ),
        ("string", "Covertech Sp. z o.o.", "Covertech Sp. z o.o."),  # kropka skrótu zostaje
        ("string", "Brak danych.", None),
        ("string", "Brakujące dokumenty", "Brakujące dokumenty"),
        ("bzp_number", "2026/BZP 00999412", "2026/BZP00999412"),
        ("bzp_number", "2026/BZP 00999497/03", "2026/BZP00999497/03"),
        ("ted_number", "2026/S 086-999073", "999073-2026"),
        ("ted_number", "999137-2026", "999137-2026"),
        ("ted_number", "87133-2026", "87133-2026"),  # numery TED z początku roku mają 5 cyfr
        ("string", "r.pr.", None),  # sam tytuł zawodowy zamiast nazwy kancelarii
        ("email", "e-mail: biuro@poczta.example.", "biuro@poczta.example"),
        ("string", "  „Dostawa   sprzętu”  ", "Dostawa sprzętu"),
        ("string", "w przetargu ZG.261.8.2026 .", "w przetargu ZG.261.8.2026"),  # OCR
        ("string", "DZP.260.99.2026 CEN7319670412925 : .", "DZP.260.99.2026 CEN7319670412925"),
        ("string", "Belmoria Systemy sp. j.", "Belmoria Systemy sp. j."),
        ("int", "9", 9),
        ("int", "dziewięć", None),
    ],
)
def test_normalizers(value_type, raw, expected):
    assert normalize(value_type, raw) == expected


def test_checksums_are_signals():
    assert checksum_ok("nip", "5260250274") is True
    assert checksum_ok("nip", "5260250275") is False
    assert checksum_ok("string", "x") is None


TEXT = """Warszawa, dnia 3 września 2026 r.
Odwołujący: Belmoria Rozwiązania S.A., NIP: 999-928-40-65
reprezentowana przez: adw. Aleksandrę Marciniak
Kwota: 7 500,00 zł
tytuł: „Zakup i dostawa sprzętu kompu-
terowego”"""


@pytest.mark.parametrize(
    ("value_type", "value", "ok"),
    [
        ("nip", "9999284065", True),
        ("nip", "9999284066", False),
        ("person_name", "Aleksandra Marciniak", True),  # odmiana w tekście
        ("person_name", "Jan Kowalski", False),
        ("amount", 7500.0, True),
        ("amount", 9100.0, False),
        ("date", "2026-09-03", True),
        ("date", "2025-09-03", False),
        ("string", "Belmoria Rozwiązania S.A.", True),
        ("string", "Belmoria Sp. z o.o.", False),
        ("string", "Zakup i dostawa sprzętu komputerowego", True),  # dzielenie wyrazu
        ("int", 9, True),
    ],
)
def test_grounding(value_type, value, ok):
    assert grounded(TextIndex(TEXT), value_type, value) is ok


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("s.sikora(olszewski-kancelaria.example", "s.sikora@olszewski-kancelaria.example"),
        ("r.malinowski(a cieslak-kancelaria.example", "r.malinowski@cieslak-kancelaria.example"),
        ("biuroG asterion.example", "biuro@asterion.example"),
        ("biuroQbiuro.example", "biuro@biuro.example"),
        ("biuroG'kontakt.example", "biuro@kontakt.example"),
        ("jan@firma.pl", "jan@firma.pl"),
        ("Gdańsk, ul. Długa", None),  # bez domeny: to nie e-mail
    ],
)
def test_email_repairs_ocr_at_sign(raw, expected):
    assert normalize("email", raw) == expected


def test_fuzzy_grounding_only_for_ocr_text_and_never_for_digits():
    ocr = "e-mail: m.wierzbigki@wierzbicki-kancglaria.ęxgmplę\nZamawiający: Zarząd Dróg w Brzozewcu\nNIP 9999284065"
    fuzzy, strict = TextIndex(ocr, fuzzy=0.8), TextIndex(ocr)
    mail = "m.wierzbicki@wierzbicki-kancelaria.example"
    assert grounded(fuzzy, "email", mail) and not grounded(strict, "email", mail)
    assert grounded(fuzzy, "string", "Zarząd Dróg w Brzozowcu")
    assert not grounded(fuzzy, "string", "Urząd Miasta Gdańsk")
    assert not grounded(fuzzy, "nip", "9999284066")  # cyfry zawsze ściśle


def test_identifier_needs_its_own_label_nearby():
    index = TextIndex("Firma C\nNIP: 999-284-40-65, REGON: 999642785\n")
    assert labelled(index, "nip", "9992844065")
    assert labelled(index, "regon", "999642785")
    assert not labelled(index, "krs", "9992844065")  # NIP w polu KRS
    assert labelled(index, "string", "cokolwiek")  # typy bez etykiety przechodzą
    # pełna nazwa rejestru też jest etykietą KRS (pełnomocnictwo: „… pod numerem 0000001764”)
    full = TextIndex(
        "wpisana do Krajowego Rejestru Sądowego pod numerem 0000001764, NIP: 5261003187"
    )
    assert labelled(full, "krs", "0000001764") and not labelled(full, "krs", "5261003187")


def test_account_keeps_country_prefix_only_when_document_has_it():
    with_pl = TextIndex("Z rachunku\nPL 68 4382 2304 9992 2952 6283 4736\n")
    without = TextIndex("Na rachunek: 60 1010 1010 0081 3622 3100 0000\n")
    assert account_as_written(with_pl, "68438223049992295262834736") == (
        "PL68438223049992295262834736"
    )
    assert account_as_written(without, "60101010100081362231000000") == (
        "60101010100081362231000000"
    )


def test_nearest_label_decides_the_identifier_type():
    index = TextIndex("Strona A\nKRS: 0000123456, NIP: 9992844065\nNIP: brak, KRS: 0000777777\n")
    assert labelled(index, "krs", "0000123456")
    assert not labelled(index, "krs", "9992844065")  # najbliżej przed NIP-em stoi „NIP”
    assert not labelled(index, "nip", "0000777777")  # „NIP: brak, KRS: …”
    assert labelled(TextIndex("NIP: 526 - 10 - 40 - 828"), "nip", "5261040828")


def test_email_repair_uses_names_and_common_words_only_for_changed_tokens():
    from odwolania2json.normalize.values import repair_email

    words = {"biuro"}
    assert (
        repair_email("a.mbak@mbak-kancelaria.example", ["Aleksandra Rybak"], words)
        == "a.rybak@rybak-kancelaria.example"
    )
    assert (
        repair_email("m.wierzbigki@wierzbicki-kancglaria.example", ["Mateusz Wierzbicki"], words)
        == "m.wierzbicki@wierzbicki-kancelaria.example"
    )
    # słowo, które stoi w treści dokumentu, nie jest błędem OCR
    assert repair_email("jan.nowak@nowak.pl", ["Jan Nowacki"], {"nowak"}) == "jan.nowak@nowak.pl"


def test_company_name_grounded_when_legal_form_is_declined():
    text = (
        "Działając w imieniu Centrum Medyczne Enel-Med spółki akcyjnej z siedzibą w Warszawie oraz "
        "Rombex Serwis spółki z ograniczoną odpowiedzialnością niniejszym udzielam pełnomocnictwa"
    )
    index = TextIndex(text)
    assert grounded(index, "string", "Centrum Medyczne Enel-Med spółka akcyjna")
    assert grounded(index, "string", "Rombex Serwis spółka z ograniczoną odpowiedzialnością")
    assert not grounded(index, "string", "Orvena Technologie spółka akcyjna")


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Centrum Medyczne Enel-Med spółki akcyjnej", "Centrum Medyczne Enel-Med spółka akcyjna"),
        (
            "Rombex Serwis spółki z ograniczoną odpowiedzialnością",
            "Rombex Serwis spółka z ograniczoną odpowiedzialnością",
        ),
        ("KORVEL SERWIS SPÓŁKI JAWNEJ", "KORVEL SERWIS SPÓŁKA JAWNA"),
        ("Remondis Sp. z o.o.", "Remondis Sp. z o.o."),
        ("Gmina Bałtów", "Gmina Bałtów"),
    ],
)
def test_org_name_legal_form_in_nominative(raw, want):
    assert normalize("org_name", raw) == want


def test_split_o_in_text_layer_is_joined():
    from odwolania2json.ingest.pdf import normalize_text

    assert normalize_text("Kancelaria Prawna Pieró g & Partnerzy, Rzeszó w") == (
        "Kancelaria Prawna Pieróg & Partnerzy, Rzeszów"
    )
    assert normalize_text("Kraków ó w") == "Kraków ó w"  # tylko po literze w tym samym słowie
