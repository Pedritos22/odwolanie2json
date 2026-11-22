"""Kontrakty między modułami (README, sekcja 7). Własność: WP0.

Zmiana pól albo sygnatur wymaga aktualizacji README 7 w tym samym PR.
Granica z WP2/WP11: ``Option``, ``DecisionClient``, ``DecisionUnavailable``,
``ClassificationSpec`` i ``Classification``. Granica z endpointem OCR (WP1/WP11):
``OCRClient``, ``OCRResult`` i ``OCRUnavailable``.

Moduł nie zawiera logiki ani wiedzy domenowej (Z4): nazwy typów dokumentów
i pól istnieją wyłącznie w ``config/``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

PageSource = Literal["text_layer", "ocr"]
DocumentStatus = Literal["matched", "no_type_match", "error"]

NONE_OPTION_ID = "__none__"
"""Id opcji „żadna z powyższych”. Dodaje ją wywołujący ``DecisionClient.choose``."""


# --- dokument wejściowy -----------------------------------------------------


@dataclass(frozen=True)
class Page:
    index: int  # 0-indeksowane
    text: str
    source: PageSource
    ocr_confidence: float | None
    flags: frozenset[str] = frozenset()  # flagi strony, np. OCR_PETLA, OCR_OBROT_180 (README 5.2)


@dataclass(frozen=True)
class Document:
    path: Path  # ścieżka bezwzględna: NIE jest cechą dla modeli (Z1)
    rel_path: Path  # względem input/, służy tylko do nazwania wyjścia
    sha256: str
    mime: str  # z magic bytes
    pages: list[Page]
    flags: frozenset[str]  # OCR, PUSTY_TEKST, NIEZNANY_FORMAT, ...


# --- OCR (WP1, ADR-2) -------------------------------------------------------


@dataclass(frozen=True)
class OCRResult:
    text: str  # zwykły tekst po konwersji z Markdownu (README 5.2)
    confidence: float | None  # exp(średni logprob); None, gdy endpoint nie zwraca logprobs
    finish_reason: str | None  # np. "stop", "length" (obcięte, zwykle pętla modelu)
    cached: bool


class OCRUnavailable(Exception):
    """Endpoint OCR nieosiągalny (sieć, timeout, brak klucza, błąd serwera po ponowieniach).

    Strona dostaje wtedy pusty tekst i flagę ``OCR_NIEDOSTEPNY`` (README 5.2).
    """


@runtime_checkable
class OCRClient(Protocol):
    name: str  # model i rewizja przypięte w config/app.yaml, do śladu i run.json

    def recognize(self, image_png: bytes) -> OCRResult:
        """Rozpoznaje tekst jednej strony (obraz PNG przygotowany przez ingest).

        Błąd transportu: ``OCRUnavailable``.
        """
        ...


# --- klasyfikacja (WP2) -----------------------------------------------------


@dataclass(frozen=True)
class ClassificationSpec:
    """Blok ``classification`` z pliku typu (README 6.1), czytany przez klasyfikator."""

    description: str
    not_this: str | None = None
    keywords: tuple[str, ...] = ()
    require_any: tuple[str, ...] = ()  # typ możliwy tylko z dowodem w tekście (regex)
    reject_if: tuple[str, ...] = ()  # typ wykluczony, gdy regex trafia
    accept_if: tuple[str, ...] = ()  # typ wybrany, gdy trafiają wszystkie (mocny dowód)


@dataclass(frozen=True)
class Classification:
    type_id: str | None  # None = negatyw („nie udało się dopasować typu”)
    confidence: float
    scores: dict[str, float]  # type_id (i NONE_OPTION_ID) → prawdopodobieństwo
    method: str  # np. "basal", "keywords", "oracle"
    rationale: str | None = None  # uzasadnienie do śladu i komunikatu (README 4.3, 5)
    uncertain: tuple[str, ...] = ()  # powody niepewności; pusta krotka = decyzja pewna


# --- model decyzyjny (wspólny dla WP2 i pól `choice`) -----------------------


@dataclass(frozen=True)
class Option:
    id: str  # klucz opcji, np. "1", "osoba_prawna", NONE_OPTION_ID
    label: str
    description: str = ""  # trafia do modelu decyzyjnego
    keywords: tuple[str, ...] = ()  # tylko dla zastępczego klienta słów kluczowych


class DecisionUnavailable(Exception):
    """Model decyzyjny nieosiągalny (sieć, timeout, brak klucza).

    Pipeline przechodzi wtedy na klienta słów kluczowych (tryb bez API, README 5).
    """


@runtime_checkable
class DecisionClient(Protocol):
    name: str  # do śladu i run.json, np. "basal-4.5B@<wersja>"

    def choose(self, text: str, question: str, options: Sequence[Option]) -> dict[str, float]:
        """Wybiera jedną z opcji.

        ``text``: fragment dokumentu przygotowany przez wywołującego, bez nazwy
        i ścieżki pliku (Z1). ``options``: co najmniej dwie, z unikalnymi ``id``.

        Zwraca rozkład ``{option.id: p}`` dla wszystkich opcji, p ≥ 0, suma 1.
        Niepewność wyraża się rozkładem, nie wyjątkiem. Błąd transportu:
        ``DecisionUnavailable``.
        """
        ...


# --- generatywny LLM (WP3, dostawca: ADR-1) ---------------------------------


@dataclass(frozen=True)
class LLMResponse:
    data: dict[str, Any]  # sparsowana odpowiedź JSON
    usage: dict[str, int]  # np. {"prompt_tokens": ..., "completion_tokens": ...}
    cached: bool


class LLMUnavailable(Exception):
    """Endpoint LLM nieosiągalny. Metody `llm` nie dają wtedy kandydatów."""


@runtime_checkable
class LLMClient(Protocol):
    name: str  # model i wersja przypięte w config/app.yaml

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any] | None = None
    ) -> LLMResponse: ...


@dataclass(frozen=True)
class Clients:
    """Zależności przekazywane do klasyfikacji i ekstrakcji (budowane z configu)."""

    decision: DecisionClient
    llm: LLMClient | None = None  # None = tryb bez API


# --- ekstrakcja i wynik ------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    value: Any  # już znormalizowana
    raw: str | None  # fragment przed normalizacją
    method: str  # regex | llm | choice | derived
    page: int | None
    valid: bool  # twarda walidacja formatu; sumy kontrolne tylko w `notes`
    notes: tuple[str, ...]
    confidence: float | None = None  # prawdopodobieństwo z `choice`
    instance: str | None = None  # instancja segmentu: jej pola rozstrzygane razem
    span: tuple[int, int] | None = None  # offsety w tekście strony (ślad, GUI)


@dataclass(frozen=True)
class FieldResult:
    path: str  # konkretna ścieżka, np. "lista[1].pole"
    value: Any
    chosen: Candidate | None
    rejected: tuple[Candidate, ...]


@dataclass(frozen=True)
class DocumentResult:
    document: Document
    status: DocumentStatus  # README 4.3
    classification: Classification | None  # None tylko przy błędzie przed klasyfikacją
    fields: tuple[FieldResult, ...]
    output: dict[str, Any] | None  # None → writer stosuje `negative_output` (4.2)
    errors: tuple[str, ...]


@dataclass(frozen=True)
class FileSummary:
    """Wiersz `traces/run_summary.json` i stdout CLI (README 4.3)."""

    input: str
    status: DocumentStatus
    type: str | None
    confidence: float | None
    output: str | None
    message: str | None = None
    uncertain: tuple[str, ...] = ()  # powody niepewności typu (README 4.3)


@dataclass(frozen=True)
class RunSummary:
    files: tuple[FileSummary, ...]
