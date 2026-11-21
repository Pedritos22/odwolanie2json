"""Ocena jakości tekstu strony bez modeli (README 5.2). Własność: WP1.

Ta sama ocena decyduje, czy warstwa tekstowa jest używalna, który obrót skanu dał
najlepszy wynik OCR i czy model się zapętlił. Lista częstych słów pochodzi z configu
(``ocr.quality.common_words``), bo to wiedza o języku dokumentów, nie o kodzie.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection

_TOKEN = re.compile(r"\S+")
_EDGE_PUNCT = "\"'„”“«»()[]{}<>.,;:!?…-–—/\\*_|"
_WORD = re.compile(r"^[^\W\d_]{1,30}$")
_NUMBERISH = re.compile(r"^[\d.,:/\-–()%+]+[a-zA-Z]{0,3}$|^[A-Za-z]{0,3}[\d.,:/\-–]+$")
_BAD_MARKERS = ("�", "(cid:")

COMMON_WORDS_TARGET = 0.15
"""Udział częstych słów, od którego ta składowa daje pełną ocenę (proza ma zwykle 0.2-0.35)."""

LOOP_REPETITION = 0.75
"""Udział powtórzonych 4-gramów, od którego tekst traktujemy jak pętlę. Formularze
(ogłoszenia, potwierdzenia bankowe) mają do ok. 0.65, więc próg jest wyżej."""


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def _clean(token: str) -> str:
    return token.strip(_EDGE_PUNCT)


def repetition_ratio(text: str, n: int = 4) -> float:
    """Udział powtórzonych n-gramów tokenów: 0 = brak powtórzeń, blisko 1 = pętla."""
    toks = tokens(text)
    if len(toks) < 2 * n:
        return 0.0
    grams = [tuple(toks[i : i + n]) for i in range(len(toks) - n + 1)]
    return 1.0 - len(set(grams)) / len(grams)


def text_quality(text: str, common_words: Collection[str] = ()) -> float:
    """Ocena w [0, 1]: czy tekst wygląda na czytelny tekst w języku dokumentów.

    Składowe: udział liter wśród znaków niebiałych, udział tokenów słowopodobnych
    (słowa albo zapisy liczb), udział częstych słów (jeśli lista jest podana),
    kara za znaki zastępcze i ``(cid:`` oraz za powtórzenia.
    """
    toks = tokens(text)
    if not toks:
        return 0.0
    non_space = sum(len(t) for t in toks)
    letters = sum(c.isalpha() for t in toks for c in t) / non_space

    cleaned = [_clean(t) for t in toks]
    wordlike = sum(1 for t in cleaned if t and (_WORD.match(t) or _NUMBERISH.match(t)))
    wordlike_ratio = wordlike / len(toks)

    parts = [(letters, 0.3), (wordlike_ratio, 0.3)]
    if common_words:
        vocab = {w.lower() for w in common_words}
        hits = sum(1 for t in cleaned if t.lower() in vocab)
        parts.append((min(1.0, hits / len(toks) / COMMON_WORDS_TARGET), 0.4))
    score = sum(v * w for v, w in parts) / sum(w for _, w in parts)

    bad = sum(text.count(m) for m in _BAD_MARKERS)
    if bad:
        score *= max(0.0, 1.0 - 10 * bad / len(toks))
    rep = repetition_ratio(text)
    if rep > LOOP_REPETITION:
        score *= max(0.0, 1.0 - (rep - LOOP_REPETITION) / (1.0 - LOOP_REPETITION))
    return round(max(0.0, min(1.0, score)), 4)


def repeated_tail(text: str, min_len: int = 20, min_repeats: int = 4) -> int | None:
    """Offset początku zapętlonego ogona albo ``None``.

    Szuka linii (albo fragmentu co najmniej ``min_len`` znaków), która powtarza się
    co najmniej ``min_repeats`` razy pod rząd na końcu tekstu, typowy objaw pętli
    modelu OCR. Zwraca offset pierwszego powtórzenia po pierwszym wystąpieniu, żeby
    obcięcie zostawiło jedną kopię.
    """
    lines = text.splitlines(keepends=True)
    if len(lines) >= min_repeats:
        last = lines[-1].strip() or (lines[-2].strip() if len(lines) > 1 else "")
        if last:
            run = 0
            i = len(lines) - 1
            while i >= 0 and (lines[i].strip() == last or not lines[i].strip()):
                if lines[i].strip() == last:
                    run += 1
                i -= 1
            if run >= min_repeats:
                first = i + 1
                while lines[first].strip() != last:
                    first += 1
                return sum(len(x) for x in lines[: first + 1])
    # pętla bez znaków nowej linii: ten sam fragment powtarzany w kółko
    for size in range(min_len, min(200, len(text) // min_repeats) + 1):
        unit = text[-size:]
        if text.endswith(unit * min_repeats):
            start = len(text) - size * min_repeats
            while text[max(0, start - size) : start] == unit:
                start -= size
            return start + size
    return None


def most_common_ngram_count(text: str, n: int = 6) -> int:
    """Liczba wystąpień najczęstszego n-gramu tokenów (do wykrywania pętli w środku tekstu)."""
    toks = tokens(text)
    if len(toks) < n:
        return 0
    counts = Counter(tuple(toks[i : i + n]) for i in range(len(toks) - n + 1))
    return counts.most_common(1)[0][1]
