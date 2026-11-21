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
    r"^(?:(?:adw\.|adwokat(?:a|owi)?|apl\.\s*adw\.|r\.\s*pr\.|radc(?:a|y|zy)\s+prawn(?:y|ego|emu)|"
    r"mec\.|mecenas|dr\s+hab\.|dr|prof\.|pan[ia]?|p\.)\s+)+",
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
    if text.lower().strip(" .") in PLACEHOLDERS:  # LLM wpisuje zaślepkę zamiast null
        return None
    return text or None


def norm_string(value: Any) -> str | None:
    return clean_text(value)


_PERSON_SEPARATORS = re.compile(r"\s*(?:[,;]|\s(?:i|oraz)\s)\s*")


def norm_person(value: Any) -> str | None:
    """Jedna osoba: bez tytułów; przy kilku osobach w jednej wartości pierwsza z nich."""
    text = clean_text(value)
    if text is None:
        return None
    text = _PERSON_SEPARATORS.split(text)[0]
    text = _PERSON_TITLES.sub("", text).strip(" ,;")
    return text or None


def norm_date(value: Any) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    low = text.lower()
    patterns: list[tuple[str, Callable[[re.Match[str]], tuple[int, int, int]]]] = [
        (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
        (r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", lambda m: (int(m[3]), int(m[2]), int(m[1]))),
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
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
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
        return round(float(num), 2)
    except ValueError:
        return None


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
    m = re.search(r"(\d{4})\s*/\s*S\s*\d{1,3}\s*[-–]\s*(\d{6})", text, re.IGNORECASE)
    if m:
        return f"{m[2]}-{m[1]}"
    m = re.search(r"\b(\d{6})\s*[-–]\s*(\d{4})\b", text)
    return f"{m[1]}-{m[2]}" if m else None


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
