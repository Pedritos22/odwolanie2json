"""Normalizatory typów wartości z README 6.2. Własność: WP6.

Każdy normalizator dostaje surową wartość (z tekstu albo z LLM) i zwraca wartość w formacie
wyjścia albo ``None``, gdy wartości nie da się sprowadzić do poprawnej postaci. Sumy kontrolne
liczymy osobno (``checksum_notes``): w danych bywają losowe, więc są tylko sygnałem (README 3.1).
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Callable
from typing import Any

_WS = re.compile(r"\s+")
MONTHS = {
    "stycznia": 1, "styczeń": 1, "styczen": 1, "sty": 1,
    "lutego": 2, "luty": 2, "lut": 2,
    "marca": 3, "marzec": 3, "mar": 3,
    "kwietnia": 4, "kwiecień": 4, "kwiecien": 4, "kwi": 4,
    "maja": 5, "maj": 5,
    "czerwca": 6, "czerwiec": 6, "cze": 6,
    "lipca": 7, "lipiec": 7, "lip": 7,
    "sierpnia": 8, "sierpień": 8, "sierpien": 8, "sie": 8,
    "września": 9, "wrzesień": 9, "wrzesnia": 9, "wrzesien": 9, "wrz": 9,
    "października": 10, "październik": 10, "pazdziernika": 10, "paź": 10, "paz": 10,
    "listopada": 11, "listopad": 11, "lis": 11,
    "grudnia": 12, "grudzień": 12, "grudzien": 12, "gru": 12,
}  # fmt: skip

_PERSON_TITLES = re.compile(
    r"^(?:(?:adw\.|adwokat(?:a|owi)?|apl\.\s*adw\.|r\.\s*pr\.|radc(?:a|y|zy|ę|ą)\s+prawn(?:y|ego|emu|ym)|aplikant\w*\s+(?:adwokack|radcowsk)\w*|"
    r"mec\.|mecenas|dr\s+hab\.|dr|prof\.|pan[iau]?|p\.)\s+)+",
    re.IGNORECASE,
)


# zaślepki, które LLM wpisuje zamiast null („nie podano” w skanie UZP 0009)
PLACEHOLDERS = frozenset(
    {
        "nie podano",
        "brak",
        "brak danych",
        "nie dotyczy",
        "nie wskazano",
        "nieznany",
        "n/a",
        "-",
        "—",
    }
)


# samodzielne znaki interpunkcji na końcu, oddzielone spacją (nie „sp. j.”, nie „o.o.”)
_TRAILING_MARKS = re.compile(r"(?:\s+[.,:;])+$")


def clean_text(value: Any) -> str | None:
    """Scala białe znaki, NFC, zdejmuje cudzysłowy obejmujące całą wartość."""
    if value is None:
        return None
    text = unicodedata.normalize("NFC", _WS.sub(" ", str(value))).strip()
    if text.endswith(("”.", '".')):  # cytat zakończony kropką zdania
        text = text[:-1]
    if text.endswith("”") and "„" not in text:  # cudzysłów otwierający został przed wartością
        text = text[:-1].rstrip()
    while len(text) >= 2 and text[0] in "\"'„“”«" and text[-1] in "\"'”“»":
        text = text[1:-1].strip()
    text = _TRAILING_MARKS.sub("", text)  # OCR: „… 2026 .”, „… CEN123 : .”
    if text.lower().strip(" .") in PLACEHOLDERS:  # LLM wpisuje zaślepkę zamiast null
        return None
    if _PERSON_TITLES.fullmatch(text + " "):  # sam tytuł („r.pr.”) jako nazwa kancelarii
        return None
    return text or None


# kropka kończąca zdanie po zwykłym słowie („… na lata 2025–2026.”), nie po skrócie („sp. z o.o.”,
# „S.A.”, „r.”): na referencjach nie zmienia żadnej z 221 wartości zakończonych kropką
_SENTENCE_DOT = re.compile(r"(?<=[^\s.]{4})\.$")


# forma prawna w mianowniku → przypadki zależne (dopełniacz, biernik, narzędnik, miejscownik). W zdaniu
# „Działając w imieniu Enel-Med spółki akcyjnej …” nazwa stoi w dopełniaczu, a wartość ma być w mianowniku.
LEGAL_FORMS: dict[str, tuple[str, ...]] = {
    "spółka z ograniczoną odpowiedzialnością": (
        "spółki z ograniczoną odpowiedzialnością",
        "spółkę z ograniczoną odpowiedzialnością",
        "spółką z ograniczoną odpowiedzialnością",
        "spółce z ograniczoną odpowiedzialnością",
    ),
    "spółka komandytowo-akcyjna": (
        "spółki komandytowo-akcyjnej",
        "spółkę komandytowo-akcyjną",
        "spółką komandytowo-akcyjną",
        "spółce komandytowo-akcyjnej",
    ),
    "spółka akcyjna": ("spółki akcyjnej", "spółkę akcyjną", "spółką akcyjną", "spółce akcyjnej"),
    "spółka komandytowa": (
        "spółki komandytowej",
        "spółkę komandytową",
        "spółką komandytową",
        "spółce komandytowej",
    ),
    "spółka jawna": ("spółki jawnej", "spółkę jawną", "spółką jawną", "spółce jawnej"),
    "spółka partnerska": (
        "spółki partnerskiej",
        "spółkę partnerską",
        "spółką partnerską",
        "spółce partnerskiej",
    ),
}


_SPACED_DASH = re.compile(r"\b([A-ZĄĆĘŁŃÓŚŹŻ]\w+)\s+[–-]\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ]\w{0,3}\b)")


def norm_org_name(value: Any) -> str | None:
    """Nazwa podmiotu: forma prawna w przypadku zależnym na końcu → mianownik
    („Centrum Medyczne Enel-Med spółki akcyjnej” → „… spółka akcyjna”); reszta nazwy bez zmian."""
    text = norm_string(value)
    if text is None:
        return None
    # „Enel – Med” → „Enel-Med”: łącznik otoczony spacjami przed krótkim członem (do 4 liter, jak w markach);
    # „Gmina Wrocław - Szkoła Podstawowa” (dwa podmioty) zostaje bez zmian
    text = _SPACED_DASH.sub(r"\1-", text)
    low = text.lower()
    for nominative, forms in LEGAL_FORMS.items():
        for form in forms:
            if low.endswith(form):
                tail = text[len(text) - len(form) :]
                new = nominative.upper() if tail.isupper() else nominative
                return text[: len(text) - len(form)] + new
    return text


def norm_string(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    last = text.rsplit(None, 1)[-1]
    if "." not in last[:-1]:
        text = _SENTENCE_DOT.sub("", text)
    return text or None


_PERSON_SEPARATORS = re.compile(r"\s*(?:[,;]|\s(?:i|oraz)\s)\s*")


def norm_person(value: Any) -> str | None:
    """Jedna osoba: bez tytułów; przy kilku osobach w jednej wartości pierwsza z nich."""
    text = clean_text(value)
    if text is None:
        return None
    text = _PERSON_SEPARATORS.split(text)[0]
    text = _PERSON_TITLES.sub("", text).strip(" ,;")
    if text.isupper():  # „DAMIAN BUDZIS”, „JOANNA PRESZ-KRÓL” z nagłówka pełnomocnictwa
        text = "-".join(
            " ".join(w.capitalize() for w in part.split(" ")) for part in text.split("-")
        )
    text = nominative(text)
    # samo nazwisko albo słowo z adresu e-mail („malkusz”) to nie jest imię i nazwisko
    if len(text.split()) < 2:
        return None
    return text


# celownik → mianownik („udziela pełnomocnictwa Wojciechowi Karwackiemu”, „Ewelinie Toborek”).
# Tylko formy, których żadne imię ani nazwisko w referencjach nie ma (311 nazwisk: 0 trafień).
_MASC_FIRST_MOBILE_E = {
    "markowi": "Marek", "jackowi": "Jacek", "pawłowi": "Paweł", "leszkowi": "Leszek",
    "bartkowi": "Bartek", "przemkowi": "Przemek", "wojtkowi": "Wojtek", "tomkowi": "Tomek",
    "zbyszkowi": "Zbyszek", "franciszkowi": "Franciszek", "józefowi": "Józef",
}  # fmt: skip
# „-ie” tylko po spółgłoskach, po których polskie imię żeńskie ma „-a” (Ewelinie, Ewie, Teresie),
# żeby obce „Marie”, „Julie” zostały bez zmian
_FEM_FIRST = (("cie", "ta"), ("rze", "ra"), ("dze", "ga"), ("ce", "ka"), ("ii", "ia"), ("ji", "ja"),
              ("li", "la"), ("nie", "na"), ("wie", "wa"), ("sie", "sa"), ("mie", "ma"),
              ("bie", "ba"), ("pie", "pa"), ("fie", "fa"), ("zie", "za"))  # fmt: skip
_ADJ_SURNAME = (("skiemu", "ski"), ("ckiemu", "cki"), ("dzkiemu", "dzki"), ("skiej", "ska"),
                ("ckiej", "cka"), ("dzkiej", "dzka"))  # fmt: skip


def _swap(token: str, pairs: tuple[tuple[str, str], ...]) -> str | None:
    low = token.lower()
    for old, new in pairs:
        if low.endswith(old) and len(token) > len(old) + 1:
            return token[: len(token) - len(old)] + new
    return None


def _masc_noun_surname(token: str) -> str:
    """„Nowakowi” → „Nowak”, „Dudkowi” → „Dudek” (ruchome e po spółgłosce), „Wilkowi” → „Wilk”."""
    if not token.lower().endswith("owi") or len(token) <= 5:
        return token
    stem = token[:-3]
    if stem[-1] == "k" and stem[-2].lower() not in "aąeęioóuyl":
        return stem[:-1] + "ek"
    return stem


# biernik → mianownik („reprezentowana przez radcę prawnego Damiana Budzisa”, „adw. Katarzynę Buchowiecką”).
# Imiona męskie z listy (biernik = dopełniacz). Formy, które są też żeńskim mianownikiem („Kamila”,
# „Dominika”, „Jarosława”), zmieniamy tylko wtedy, gdy nazwisko też stoi w bierniku.
_MASC_NAMES = [
    "Adam",
    "Adrian",
    "Albert",
    "Aleksander",
    "Andrzej",
    "Antoni",
    "Arkadiusz",
    "Artur",
    "Bartłomiej",
    "Bartosz",
    "Bogdan",
    "Bogusław",
    "Borys",
    "Cezary",
    "Czesław",
    "Damian",
    "Daniel",
    "Dariusz",
    "Dawid",
    "Dominik",
    "Edward",
    "Emil",
    "Eryk",
    "Eugeniusz",
    "Fabian",
    "Feliks",
    "Filip",
    "Franciszek",
    "Gabriel",
    "Grzegorz",
    "Henryk",
    "Hubert",
    "Igor",
    "Ignacy",
    "Ireneusz",
    "Jacek",
    "Jakub",
    "Jan",
    "Janusz",
    "Jarosław",
    "Jerzy",
    "Józef",
    "Julian",
    "Juliusz",
    "Kacper",
    "Kajetan",
    "Kamil",
    "Karol",
    "Kazimierz",
    "Konrad",
    "Krystian",
    "Krzysztof",
    "Leszek",
    "Lucjan",
    "Łukasz",
    "Maciej",
    "Maksymilian",
    "Marcin",
    "Marek",
    "Marian",
    "Mariusz",
    "Mateusz",
    "Michał",
    "Mikołaj",
    "Miłosz",
    "Mirosław",
    "Norbert",
    "Oskar",
    "Patryk",
    "Paweł",
    "Piotr",
    "Przemysław",
    "Radosław",
    "Rafał",
    "Remigiusz",
    "Robert",
    "Roman",
    "Ryszard",
    "Sebastian",
    "Sławomir",
    "Stanisław",
    "Stefan",
    "Szymon",
    "Tadeusz",
    "Tomasz",
    "Tymoteusz",
    "Wacław",
    "Waldemar",
    "Wiesław",
    "Wiktor",
    "Witold",
    "Władysław",
    "Wojciech",
    "Zbigniew",
    "Zdzisław",
    "Zenon",
]


def _masc_genitive(name: str) -> str:
    low = name.lower()
    if low.endswith(("ek", "eł")) and low not in {"henryk"}:  # Marek → Marka, Paweł → Pawła
        return name[:-2] + name[-1] + "a"
    if low.endswith(("i", "y")):  # Antoni → Antoniego, Jerzy → Jerzego
        return name + "ego"
    return name + "a"


_MASC_ACC = {_masc_genitive(n).lower(): n for n in _MASC_NAMES}
_FEM_NOMINATIVE_TOO = {
    "kamila",
    "dominika",
    "daniela",
    "gabriela",
    "jana",
    "juliana",
    "mariana",
    "huberta",
}


def _masc_acc_surname(token: str) -> str | None:
    """„Kowalskiego” → „Kowalski”, „Budzisa” → „Budzis”, „Dudka” → „Dudek”, „Wardę” → „Warda”."""
    if adj := _swap(token, (("skiego", "ski"), ("ckiego", "cki"), ("dzkiego", "dzki"))):
        return adj
    low = token.lower()
    if low.endswith("ę") and len(token) > 3:
        return token[:-1] + "a"
    if low.endswith(("ska", "cka", "dzka")):  # żeńskie nazwisko w mianowniku
        return None
    if low.endswith("a") and len(token) > 3 and low[-2] not in "aąeęioóuy":
        stem = token[:-1]
        if (
            stem[-1] in "kl" and stem[-2].lower() not in "aąeęioóuyl"
        ):  # Dudka → Dudek, Wróbla → Wróbel
            return stem[:-1] + "e" + stem[-1]
        return stem
    return None


def _strong_masc_acc(token: str) -> bool:
    """Biernik męski nie do pomylenia z mianownikiem żeńskim („Kowalskiego”, „Sikorę”)."""
    return token.lower().endswith(("skiego", "ckiego", "dzkiego", "ę"))


def _accusative(first: str, rest: list[str]) -> str | None:
    low = first.lower()
    if (
        low.endswith("ę") and len(first) >= 3
    ):  # żeńskie: Ewę, Katarzynę, Natalię; mianownik nie kończy się na „ę”
        tail = [t[:-1] + "a" if t.lower().endswith(("ą", "ę")) and len(t) > 3 else t for t in rest]
        return " ".join([first[:-1] + "a", *tail])
    if low in _MASC_ACC:
        tail = [_masc_acc_surname(t) for t in rest]
        ambiguous = low in _FEM_NOMINATIVE_TOO or low.endswith("sława")
        if not ambiguous or any(_strong_masc_acc(t) for t in rest):  # „Kamila Sikora” to mianownik
            return " ".join([_MASC_ACC[low], *(n or t for n, t in zip(tail, rest, strict=True))])
    return None


def nominative(text: str) -> str:
    """Imię i nazwisko w celowniku albo bierniku → mianownik; inne formy bez zmian."""
    tokens = text.split()
    if len(tokens) < 2 or not all(t[:1].isupper() for t in tokens):
        return text
    first, rest = tokens[0], tokens[1:]
    if (acc := _accusative(first, rest)) is not None:
        return acc
    low = first.lower()
    if low in _MASC_FIRST_MOBILE_E or (low.endswith("owi") and len(first) > 5):
        head = _MASC_FIRST_MOBILE_E.get(low) or first[:-3]
        tail = []
        for t in rest:  # nazwisko męskie: „Karwackiemu” → „Karwacki”, „Nowakowi” → „Nowak”
            adj = _swap(t, _ADJ_SURNAME[:3])
            tail.append(adj or _masc_noun_surname(t))
        return " ".join([head, *tail])
    if not low.endswith("a") and (fem := _swap(first, _FEM_FIRST)) and fem.lower().endswith("a"):
        # nazwisko żeńskie przymiotnikowe się odmienia („Kowalskiej”), rzeczownikowe nie („Toborek”)
        tail = [_swap(t, _ADJ_SURNAME[3:]) or t for t in rest]
        return " ".join([fem, *tail])
    return text


def norm_date(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    low = text.lower()
    patterns: list[tuple[str, Callable[[re.Match[str]], tuple[int, int, int]]]] = [
        (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
        # OCR wstawia spacje przy kropkach („11.05. 2026”, „11 .05.2026”)
        (
            r"\b(\d{1,2})\s?[./-]\s?(\d{1,2})\s?[./-]\s?(\d{4})\b",
            lambda m: (int(m[3]), int(m[2]), int(m[1])),
        ),
        (r"\b(\d{4})[./](\d{1,2})[./](\d{1,2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
        (
            r"\b(\d{1,2})\s+([a-ząćęłńóśźż]+)\.?\s+(\d{4})\b",
            lambda m: (int(m[3]), MONTHS.get(m[2], 0), int(m[1])),
        ),
    ]
    for pattern, parts in patterns:
        m = re.search(pattern, low)
        if m:
            try:
                return dt.date(*parts(m)).isoformat()
            except ValueError:
                continue
    return None


def norm_amount(value: Any) -> float | None:
    """Kwota bez znaku: „-7 500,00 PLN” w potwierdzeniu to obciążenie rachunku, a nie kwota ujemna."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return abs(float(value))
    text = clean_text(value)
    if text is None:
        return None
    m = re.search(r"-?\d[\d\s .,']*", text)
    if not m:
        return None
    num = re.sub(r"[\s ']", "", m.group(0)).rstrip(".,")
    if "," in num and "." in num:
        dec = "," if num.rfind(",") > num.rfind(".") else "."
        num = num.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in num:
        whole, _, frac = num.rpartition(",")
        num = (whole.replace(",", "") + "." + frac) if len(frac) <= 2 else num.replace(",", "")
    elif num.count(".") == 1 and len(num.rpartition(".")[2]) == 3:
        num = num.replace(".", "")  # 7.500 = tysiące
    elif num.count(".") > 1:
        whole, _, frac = num.rpartition(".")
        num = whole.replace(".", "") + ("." + frac if len(frac) <= 2 else frac)
    try:
        return abs(round(float(num), 2))
    except ValueError:
        return None


_REF_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]{3,59}")


def norm_ref_id(value: Any) -> str | None:
    """Identyfikator transakcji: jeden token z co najmniej 4 cyframi („CEN2604016344389”,
    „PB-4822-811457”, „20260512/123456”). Zdanie (np. fragment innego pola) odpada."""
    text = clean_text(value)
    if text is None:
        return None
    text = text.strip(" .,;:")
    if not _REF_ID.fullmatch(text) or sum(c.isdigit() for c in text) < 4:
        return None
    return text


_CASE_SEP = re.compile(r"\s*([/.\-])\s*")


def norm_case_number(value: Any) -> str | None:
    """Znak postępowania bez spacji przy separatorach: OCR i łamanie linii dają „ZP/ 134/2026”,
    „WID. 271.24.2026”; w referencjach 0 numerów ma spację przy „/ . -”. Spacja między członami
    („ZP 7/2026”) zostaje."""
    text = clean_text(value)
    if text is None:
        return None
    text = _CASE_SEP.sub(r"\1", text).strip(" ,;:")
    return text or None


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value)) if value is not None else ""


def _fixed_digits(
    lengths: tuple[int, ...], pad_to: int | None = None
) -> Callable[[Any], str | None]:
    def norm(value: Any) -> str | None:
        d = digits(value)
        if pad_to and 0 < len(d) < pad_to:
            d = d.zfill(pad_to)
        return d if len(d) in lengths else None

    return norm


norm_nip = _fixed_digits((10,))
norm_regon = _fixed_digits((9, 14))
norm_krs = _fixed_digits((10,), pad_to=10)
norm_pesel = _fixed_digits((11,))
norm_account = _fixed_digits((26,))


_OCR_AT = re.compile(r"([a-z0-9._+-])\s*(?:\(\s*[aG@]?\s*|[©®]\s*|G\s+)(?=[\w-]+\.[\w-])")
# „Q” albo „G” wklejone w miejsce „@” między małymi literami („biuroQbiuro.example”, „biuroG'kontakt…”)
_OCR_AT_GLUED = re.compile(r"([a-z0-9._+-])[QG]['’`]?(?=[a-z0-9-]+\.[a-z0-9-])")


def norm_email(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    if "@" not in text:  # OCR czyta „@” jako „(a”, „(G”, „(”, „©”, „Q”, „G”
        text = _OCR_AT.sub(r"\1@", text, count=1)
    if "@" not in text:
        text = _OCR_AT_GLUED.sub(r"\1@", text, count=1)
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    return m.group(0) if m else None


def norm_bzp(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    m = re.search(r"(\d{4})\s*/\s*BZP\s*(\d{8})(?:\s*/\s*(\d{2}))?", text, re.IGNORECASE)
    if not m:
        return None
    return f"{m[1]}/BZP{m[2]}" + (f"/{m[3]}" if m[3] else "")


def norm_ted(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    m = re.search(r"(\d{4})\s*/\s*S\s*\d{1,3}\s*[-–]\s*(\d{5,6})", text, re.IGNORECASE)
    if m:
        return f"{m[2]}-{m[1]}"
    m = re.search(r"\b(\d{5,6})\s*[-–]\s*(\d{4})\b", text)
    return f"{m[1]}-{m[2]}" if m else None


# słowa w adresach e-mail, które OCR przekręca („kancglaria”, „exammę”)
EMAIL_WORDS = ("kancelaria", "kancelarii", "adwokaci", "adwokacka", "prawna", "prawni", "legal",
               "biuro", "sekretariat", "kontakt", "office", "example", "poczta")  # fmt: skip
_ASCII = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def repair_email(email: str, names: list[str], text_words: set[str]) -> str:
    """Poprawia fragmenty e-maila po OCR do nazwiska z dokumentu albo typowego słowa.

    Fragment (litery między „.”, „@”, „-”, „_”) zmienia się tylko o 1–2 litery, gdy nie występuje
    w tekście jako osobne słowo, a przy 2 literach musi się zgadzać początek albo koniec.
    """
    vocab = {w.lower().translate(_ASCII) for n in names for w in n.split() if len(w) >= 4}
    vocab |= set(EMAIL_WORDS)

    def fix(m: re.Match[str]) -> str:
        tok = m.group(0)
        low = tok.lower()
        if len(low) < 4 or low in vocab or low in text_words:
            return tok
        best = min(vocab, key=lambda w: _distance(low, w))
        d = _distance(low, best)
        if d == 1 or (d == 2 and len(best) >= 5 and (low[:2] == best[:2] or low[-2:] == best[-2:])):
            return best
        return tok

    return re.sub(r"[^\W\d_]+", fix, email)


def norm_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = clean_text(value)
    if text is None or not re.fullmatch(r"-?\d+", text):
        return None
    return int(text)


NORMALIZERS: dict[str, Callable[[Any], Any]] = {
    "string": norm_string,
    "int": norm_int,
    "date": norm_date,
    "amount": norm_amount,
    "nip": norm_nip,
    "regon": norm_regon,
    "krs": norm_krs,
    "pesel": norm_pesel,
    "account_number": norm_account,
    "email": norm_email,
    "person_name": norm_person,
    "bzp_number": norm_bzp,
    "ted_number": norm_ted,
    "ref_id": norm_ref_id,
    "org_name": norm_org_name,
    "case_number": norm_case_number,
    "enum": norm_string,
}


def normalize(value_type: str, value: Any) -> Any:
    return NORMALIZERS[value_type](value)


# --- sumy kontrolne (tylko sygnał) ------------------------------------------------


def _weighted(d: str, weights: tuple[int, ...], mod: int = 11) -> int:
    return sum(int(c) * w for c, w in zip(d, weights, strict=False)) % mod


def checksum_ok(value_type: str, value: str) -> bool | None:
    """True/False dla typów z sumą kontrolną, None dla pozostałych."""
    if value_type == "nip" and len(value) == 10:
        return _weighted(value, (6, 5, 7, 2, 3, 4, 5, 6, 7)) % 10 == int(value[9])
    if value_type == "regon" and len(value) == 9:
        return _weighted(value, (8, 9, 2, 3, 4, 5, 6, 7)) % 10 == int(value[8])
    if value_type == "pesel" and len(value) == 11:
        s = sum(int(c) * w for c, w in zip(value, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3), strict=False))
        return (10 - s % 10) % 10 == int(value[10])
    if value_type == "account_number":
        value = value.removeprefix("PL")  # zapis jak w dokumencie (account_as_written)
        if len(value) == 26:
            return int(value[2:] + "2521" + value[:2]) % 97 == 1  # PL = 25 21
    return None
