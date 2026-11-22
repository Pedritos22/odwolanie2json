"""Czy wartość da się powiązać z tekstem dokumentu (zasada Z2, README 10). Własność: WP6.

LLM potrafi „poprawić” nazwę albo zmyślić numer. Wartość, której nie ma w tekście,
odrzucamy. Porównanie jest tolerancyjne tam, gdzie tekst i wyjście różnią się zapisem:
cyfry bez separatorów, scalone białe znaki, cudzysłowy, odmiana imion i nazwisk.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from .values import LEGAL_FORMS, MONTHS, clean_text, digits

_QUOTES = str.maketrans({"„": '"', "”": '"', "“": '"', "«": '"', "»": '"', "‘": "'", "’": "'"})
_DASHES = str.maketrans({"–": "-", "—": "-", "­": ""})
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_NUMBER_SPAN = re.compile(r"(?:PL)?\d[\d  \-./\n]*\d|\d")  # numer bywa złamany między liniami

DIGIT_TYPES = frozenset({"nip", "regon", "krs", "pesel", "account_number"})
UNGROUNDED_TYPES = frozenset({"int", "enum"})  # decyzje, nie cytaty
# numer identyfikacyjny stoi przy swojej etykiecie („KRS: …”, „NIP …”): najbliższa etykieta numeru
# przed wartością (w 60 znakach) musi być jej typu. Bez tego LLM wpisuje NIP w pole KRS, gdy podmiot
# nie ma KRS, także w układzie „KRS: …, NIP: …” innej strony. Na referencjach dane/, skany i web
# warunek spełnia każda wartość obecna w tekście (README 6.2).
ID_TYPES = frozenset({"nip", "regon", "krs", "pesel"})
# „Krajowego Rejestru Sądowego pod numerem 0000001764” (pełnomocnictwo Budimex) to etykieta KRS
_ID_LABEL = re.compile(
    r"\b(NIP|REGON|KRS|PESEL|Krajow\w*\s+Rejestr\w*\s+Sądow\w*)\b", re.IGNORECASE
)
LABEL_WINDOW = 60
# identyfikator transakcji też stoi przy etykiecie („Nr transakcji”, „Identyfikator transakcji/EndToEndId”,
# „Referencje banku”, „Numer referencyjny”). Bez niej LLM bierze fragment tytułu („PN/58/2026/DOS”), numer
# postępowania albo nazwę pliku wydruku („pkr_trans_details_…”). Na referencjach dane/, skany, web, fresh,
# blind i synthetic: 106/106 numerów ma etykietę w LABEL_WINDOW przed sobą, 0/8 fałszywych ze skanów UZP.
_REF_LABEL = re.compile(
    r"\bnr\b|\bnumer\w*|identyfikator\w*|\bid\b|referencj\w*|reference|end\s*-?\s*to\s*-?\s*end\w*"
    r"|klucz\w*|transakcj\w*|\bref\b",
    re.IGNORECASE,
)
_SEP = r"[\s\-./]{0,4}"  # między cyframi: spacja, myślnik, kropka, koniec linii z wcięciem


def declined_legal_forms(name: str) -> list[str]:
    """Ta sama nazwa z formą prawną w przypadkach zależnych (gdy nazwa kończy się formą w mianowniku)."""
    low = name.lower()
    for nominative, forms in LEGAL_FORMS.items():
        if low.endswith(nominative):
            stem = name[: len(name) - len(nominative)]
            return [stem + f for f in forms]
    return []


def _label_type(label: str) -> str:
    return "krs" if label.lower().startswith("krajow") else label.lower()


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_QUOTES).translate(_DASHES)
    text = re.sub(r"-\n(?=\w)", "", text)  # dzielenie wyrazów na końcu linii
    return re.sub(r"\s+", " ", text).lower()


def _stem(word: str) -> str:
    return word[: max(3, len(word) - 3)]


class TextIndex:
    """Indeks tekstu dokumentu do szybkich sprawdzeń zakotwiczenia.

    ``fuzzy`` (podobieństwo 0–1) włączamy dla tekstu z OCR: LLM często poprawia błędy OCR
    („kancglaria” → „kancelaria”), a wartość poprawiona nie występuje w tekście dosłownie.
    Cyfr nie poprawiamy nigdy: tam LLM nie zna prawdziwej wartości.
    """

    def __init__(self, text: str, fuzzy: float | None = None):
        self.raw = text
        self.flat = _fold(text)
        self.words = set(_WORD.findall(self.flat))
        self.numbers = {digits(m.group(0)) for m in _NUMBER_SPAN.finditer(text)}
        self.fuzzy = fuzzy
        self._tokens = self.flat.split()

    def similar(self, value: str) -> bool:
        """Czy w tekście jest fragment o podobieństwie co najmniej ``fuzzy`` (okno słów)."""
        if self.fuzzy is None:
            return False
        target = _fold(value)
        n = max(1, len(target.split()))
        stems = {w[:3] for w in _WORD.findall(target) if len(w) >= 3}
        for size in {max(1, n - 1), n, n + 1}:
            for i in range(len(self._tokens) - size + 1):
                cand = " ".join(self._tokens[i : i + size])
                if stems and not any(st in cand for st in stems):
                    continue
                if SequenceMatcher(None, target, cand).ratio() >= self.fuzzy:
                    return True
        return False

    def has_text(self, value: str) -> bool:
        return _fold(value) in self.flat

    def has_digits(self, value: str) -> bool:
        d = digits(value)
        return bool(d) and any(d in n for n in self.numbers)

    def word_coverage(self, value: str) -> float:
        words = _WORD.findall(_fold(value))
        if not words:
            return 0.0
        return sum(1 for w in words if w in self.words) / len(words)

    def has_name(self, value: str) -> bool:
        """Każde słowo imienia i nazwiska (rdzeń) występuje w tekście: dopuszcza odmianę."""
        words = _WORD.findall(_fold(value))
        if not words:
            return False
        return all(any(t.startswith(_stem(w)) for t in self.words) for w in words)


def labelled(index: TextIndex, value_type: str, value: Any) -> bool:
    """Czy numer identyfikacyjny występuje w tekście z etykietą swojego typu jako najbliższą przed sobą.

    Typy spoza ``ID_TYPES`` zawsze przechodzą. Cyfry mogą być rozdzielone spacją, myślnikiem,
    kropką albo końcem linii („999-295-65-50”, „526 - 10 - 40 - 828”).
    """
    if value_type == "ref_id" and value is not None:
        token = re.compile(r"(?<![\w])" + re.escape(str(value)) + r"(?![\w])")
        return any(
            _REF_LABEL.search(index.raw, max(0, m.start() - LABEL_WINDOW), m.start())
            for m in token.finditer(index.raw)
        )
    d = digits(str(value)) if value is not None else ""
    if value_type not in ID_TYPES or not d:
        return True
    number = re.compile(r"(?<!\d)" + _SEP.join(d) + r"(?!\d)")
    for m in number.finditer(index.raw):
        labels = list(_ID_LABEL.finditer(index.raw, max(0, m.start() - LABEL_WINDOW), m.start()))
        if labels and _label_type(labels[-1].group(1)) == value_type:
            return True
    return False


def account_as_written(index: TextIndex, value: str) -> str:
    """Rachunek w zapisie z dokumentu: z prefiksem „PL”, gdy dokument go podaje przy tym numerze.

    Ustalenie z organizatorami (2026-11-21): numer rachunku ma być taki jak w dokumencie;
    brak „PL” w części wzorcowych JSON-ów to błąd, którego nie ma w zbiorze oceny (README 3.4).
    """
    d = digits(value)
    if not d:
        return value
    number = re.compile(r"(?<![A-Za-z\d])PL\s{0,3}" + r"\s{0,3}".join(d) + r"(?!\d)")
    return f"PL{d}" if number.search(index.raw) else d


_ACCOUNT_SPAN = re.compile(r"(?<![\d])(?:PL\s?)?\d{2}(?:[ \t]?\d{4}){6}(?![\d])")


def complete_account(index: TextIndex, raw: Any) -> str | None:
    """Pełny 26-cyfrowy rachunek z tekstu, gdy LLM podał jego fragment („PL62” obcięte w tabeli).

    Zwraca rachunek tylko wtedy, gdy w tekście jest dokładnie jeden taki, który zawiera podane cyfry
    (co najmniej 10). Inaczej ``None``: zgadywanie między dwoma rachunkami dokumentu byłoby gorsze
    od pustego pola.
    """
    d = digits(raw) if raw is not None else ""
    if not 10 <= len(d) < 26:
        return None
    full = {digits(m.group(0)) for m in _ACCOUNT_SPAN.finditer(index.raw)}
    hits = [n for n in full if d in n]
    return hits[0] if len(hits) == 1 else None


def grounded(index: TextIndex, value_type: str, value: Any, *, long_string: bool = False) -> bool:
    """Czy znormalizowana wartość ma pokrycie w tekście dokumentu."""
    if value is None or value_type in UNGROUNDED_TYPES:
        return True
    text = str(value)
    if value_type in DIGIT_TYPES:
        return index.has_digits(text)
    if value_type == "amount":
        whole = str(int(float(value)))
        return any(n.startswith(whole) or n == whole for n in index.numbers)
    if value_type == "date":
        year, month, day = text.split("-")
        if year not in index.numbers and not any(year in n for n in index.numbers):
            return False
        month_names = {k for k, v in MONTHS.items() if v == int(month)}
        has_month = bool(month_names & index.words) or any(month in n for n in index.numbers)
        return has_month and any(str(int(day)) in n for n in index.numbers)
    if value_type == "bzp_number":
        return index.has_digits(text.split("BZP")[1][:8])
    if value_type == "ted_number":
        return index.has_digits(text.split("-")[0])
    if value_type == "email":
        return index.has_text(text) or index.similar(text)
    if value_type == "person_name":
        return index.has_name(text) or index.similar(text)
    if (
        value_type == "case_number"
    ):  # tekst ma „ZP/ 134/2026”, wartość jest bez spacji przy separatorach
        squeezed = re.sub(r"\s*([/.\-])\s*", r"\1", index.flat)
        return _fold(text) in squeezed or index.similar(text)
    cleaned = clean_text(text) or ""
    if index.has_text(cleaned):
        return True
    if any(index.has_text(v) for v in declined_legal_forms(cleaned)):
        return True
    if long_string and index.word_coverage(cleaned) >= 0.9:
        return True
    return index.similar(cleaned)
