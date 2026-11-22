"""Ładowanie i walidacja konfiguracji (README 6). Własność: WP0.

Kod zna wyłącznie gramatykę formatu configu i listę wbudowanych typów wartości.
Nazwy typów dokumentów, pól, segmentów i słowników istnieją tylko w ``config/`` (Z4).

Uruchomienie walidatora:  ``python -m odwolania2json.registry [katalog_config]``
Eksport JSON Schema:      ``python -m odwolania2json.registry --write-schema``
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .models import ClassificationSpec

DEFAULT_CONFIG_DIR = Path("config")

VALUE_TYPES: frozenset[str] = frozenset(
    {
        "string",
        "int",
        "date",
        "amount",
        "nip",
        "regon",
        "krs",
        "pesel",
        "account_number",
        "email",
        "person_name",
        "bzp_number",
        "ted_number",
        "ref_id",
        "org_name",
        "case_number",
        "enum",
    }
)
"""Wbudowane typy wartości (README 6.2). Implementacje: ``normalize/`` (WP6)."""

_KEY = r"[A-Za-z_][A-Za-z0-9_-]*"
_PATH_RE = re.compile(rf"^{_KEY}(\[\])?(\.{_KEY}(\[\])?)*$")
_ID_RE = r"^[a-z][a-z0-9_]*$"
_MACRO_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


class ConfigError(Exception):
    """Config niepoprawny. ``errors`` zawiera wszystkie znalezione błędy, nie tylko pierwszy."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


# --- modele formatu (README 6) ----------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


PageRange = tuple[int, int | None]


class TextSpec(_Strict):
    pages: PageRange = Field(default=(1, None), description="[od, do], 1-indeksowane, włącznie")
    max_chars: int | None = Field(default=None, gt=0)


class ClassificationModel(_Strict):
    description: str = Field(min_length=1)
    not_this: str | None = None
    keywords: tuple[str, ...] = ()
    require_any: tuple[str, ...] = Field(
        default=(),
        description="typ możliwy tylko, gdy tekst klasyfikacji pasuje do któregoś wzorca (dowód typu)",
    )
    reject_if: tuple[str, ...] = Field(
        default=(), description="typ wykluczony, gdy tekst klasyfikacji pasuje do któregoś wzorca"
    )
    accept_if: tuple[str, ...] = Field(
        default=(),
        description="typ wybrany, gdy tekst pasuje do wszystkich wzorców (mocny dowód), chyba że reject_if",
    )


class SegmentSpec(_Strict):
    start: str = Field(description="regex etykiety otwierającej segment")
    end: str | tuple[str, ...] | None = Field(
        default=None, description="pierwsze trafienie po start kończy segment"
    )
    within: str | None = Field(default=None, description="szukaj wewnątrz innego segmentu")
    pages: PageRange | None = None
    multiple: bool = Field(
        default=False, description="wszystkie wystąpienia; pola instancji rozstrzygane razem"
    )
    split: str | None = Field(default=None, description="regex podziału na elementy listy")
    fallback: Literal["none", "parent"] = "none"


class ListSpec(_Strict):
    segment: str | None = None
    foreign_segments: tuple[str, ...] = Field(
        default=(),
        description="segmenty innych stron: numer NIP/REGON/KRS, który w tekście stoi tylko w nich, "
        "nie należy do elementu tej listy",
    )
    min_items: int = Field(default=1, ge=0)
    max_items: int | None = Field(default=None, ge=1)
    description: str | None = None


class RegexMethod(_Strict):
    pattern: str = Field(description="wzorzec z grupą nazwaną; makra jako {{NAZWA}}")
    group: str = "v"
    occurrence: Literal["first", "last", "all"] = "first"
    reject_line: str | None = Field(
        default=None, description="odrzuć trafienie, jeśli jego linia pasuje do wzorca"
    )
    value: int | str | None = Field(
        default=None,
        description="stała wartość przy trafieniu (np. 1 dla „Lider”); wtedy wzorzec nie potrzebuje grupy",
    )
    whole_text: bool = Field(
        default=False,
        description="szukaj w całym tekście zamiast w segmencie pola; w polu listy tylko dla elementu 0",
    )
    all_pages: bool = Field(
        default=False,
        description="szukaj we wszystkich stronach dokumentu, nie tylko w text.pages (pole spoza list)",
    )

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return {
            "anyOf": [{"type": "string", "description": "skrót: sam wzorzec"}, handler(core_schema)]
        }


class LlmMethod(_Strict):
    when: Literal["fallback", "always"] = "fallback"
    hint: str | None = None


class ChoiceContext(_Strict):
    segment: str | None = None
    regex: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> ChoiceContext:
        if (self.segment is None) == (self.regex is None):
            raise ValueError("context wymaga dokładnie jednego z: segment, regex")
        return self


class ChoiceOverride(_Strict):
    context: ChoiceContext
    options: tuple[int | str, ...] = Field(
        min_length=1, description="opcje, przy których decyzja z tego wycinka zastępuje główną"
    )
    min_confidence: float = Field(
        default=0.8, ge=0, le=1, description="niższa pewność wycinka override → decyzja główna"
    )


class ChoiceMethod(_Strict):
    question: str = Field(min_length=1)
    context: ChoiceContext | tuple[ChoiceContext, ...] | None = Field(
        default=None,
        description="wycinek tekstu dla modelu decyzyjnego; lista: pierwszy, który jest w tekście",
    )
    override: ChoiceOverride | None = Field(
        default=None,
        description="drugi wycinek; jego decyzja wygrywa tylko, gdy wskaże jedną z override.options",
    )
    allow_none: bool = True
    min_confidence: float = Field(default=0.5, ge=0, le=1)

    @model_validator(mode="after")
    def _non_empty_context(self) -> ChoiceMethod:
        if isinstance(self.context, tuple) and not self.context:
            raise ValueError("choice.context: pusta lista")
        return self

    @property
    def contexts(self) -> tuple[ChoiceContext, ...]:
        if self.context is None:
            return ()
        return self.context if isinstance(self.context, tuple) else (self.context,)


class Presence(_Strict):
    from_: str = Field(alias="from")
    present: Any = 1
    absent: Any = 0


class DerivedMethod(_Strict):
    lookup: str | None = Field(default=None, description="id słownika")
    from_: str | None = Field(default=None, alias="from", description="ścieżka pola źródłowego")
    const: Any = None
    presence: Presence | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> DerivedMethod:
        kinds = [k for k in ("lookup", "const", "presence") if k in self.model_fields_set]
        if len(kinds) != 1:
            raise ValueError("derived wymaga dokładnie jednego z: lookup, const, presence")
        if (self.lookup is not None) != (self.from_ is not None):
            raise ValueError("derived.lookup wymaga 'from' (i odwrotnie)")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in ("lookup", "const", "presence") if k in self.model_fields_set)

    @property
    def source(self) -> str | None:
        if self.presence is not None:
            return self.presence.from_
        return self.from_


METHOD_KINDS = ("regex", "llm", "choice", "derived")


class MethodSpec(_Strict):
    regex: RegexMethod | None = None
    llm: LlmMethod | None = None
    choice: ChoiceMethod | None = None
    derived: DerivedMethod | None = None

    @model_validator(mode="before")
    @classmethod
    def _short_forms(cls, data: Any) -> Any:
        if isinstance(data, str):
            if data == "llm":
                return {"llm": {}}
            raise ValueError(f"nieznana metoda {data!r}: skrót bez parametrów ma tylko 'llm'")
        if isinstance(data, dict):
            data = dict(data)
            if "llm" in data and data["llm"] is None:
                data["llm"] = {}
            if isinstance(data.get("regex"), str):
                data["regex"] = {"pattern": data["regex"]}
        return data

    @model_validator(mode="after")
    def _exactly_one(self) -> MethodSpec:
        if len([k for k in METHOD_KINDS if getattr(self, k) is not None]) != 1:
            raise ValueError("metoda wymaga dokładnie jednego klucza: regex, llm, choice, derived")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in METHOD_KINDS if getattr(self, k) is not None)

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return {"anyOf": [{"const": "llm"}, handler(core_schema)]}


class MinItems(_Strict):
    list_: str = Field(alias="list", description="prefiks listy, np. 'a[]'")
    n: int = Field(ge=1)


class FieldEquals(_Strict):
    field: str = Field(description="ścieżka innego pola (ta sama instancja listy)")
    value: Any


class NullUnless(_Strict):
    """Pole jest ``null``, dopóki warunek nie jest spełniony (dokładnie jeden warunek)."""

    min_items: MinItems | None = None
    equals: FieldEquals | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> NullUnless:
        if (self.min_items is None) == (self.equals is None):
            raise ValueError("null_unless wymaga dokładnie jednego z: min_items, equals")
        return self


class FieldSpec(_Strict):
    path: str
    type: str
    nullable: bool = True
    description: str | None = None
    segment: str | None = None
    options: dict[int | str, str] | None = None
    dictionary: str | None = None
    null_unless: NullUnless | None = None
    differs_from: str | None = Field(
        default=None,
        description="ścieżka innego pola; kandydat równy jego wartości odpada i wygrywa następny",
    )
    compare: Literal["exact", "long_string"] = Field(
        default="exact", description="tylko dla ewaluacji (README 8.3)"
    )
    methods: tuple[MethodSpec, ...] = ()


class DocTypeModel(_Strict):
    id: str = Field(pattern=_ID_RE)
    version: int = Field(ge=1)
    label: str = Field(min_length=1)
    classification: ClassificationModel
    text: TextSpec = TextSpec()
    segments: dict[str, SegmentSpec] = {}
    lists: dict[str, ListSpec] = {}
    fields: tuple[FieldSpec, ...] = Field(min_length=1)


class DictEntry(_Strict):
    key: int | str
    value: str = Field(min_length=1, description="dokładny tekst do JSON-a")
    description: str | None = Field(default=None, description="opis opcji dla modelu decyzyjnego")
    keywords: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()


class DictionaryModel(_Strict):
    id: str = Field(pattern=_ID_RE)
    key_type: Literal["int", "str"]
    entries: tuple[DictEntry, ...] = Field(min_length=1)


class PatternsModel(_Strict):
    macros: dict[str, str] = {}


class UncertainConfig(_Strict):
    """Kiedy typ dokumentu jest „niepewny” (README 4.3, 6): plik trafia na listę do sprawdzenia."""

    enabled: bool = Field(default=True, description="false: bez oznaczania niepewności")
    none_margin_from: float = Field(
        default=-0.2,
        ge=-1,
        le=1,
        description="typ niepewny, gdy p(żaden) − p(typ) przekracza tę wartość (strefa przy granicy)",
    )
    second_view_chars: int | None = Field(
        default=1500,
        ge=200,
        description="drugi widok: początek tekstu; inna decyzja → niepewny (null: bez drugiego widoku)",
    )
    output: Literal["best_guess", "empty_object"] = Field(
        default="best_guess",
        description="best_guess: JSON najlepszego typu z flagą; empty_object: {} jak dla negatywu",
    )


class DecisionConfig(_Strict):
    backend: Literal["keywords", "llm", "basal"] = "keywords"
    basal: dict[str, Any] = Field(default={}, description="format definiuje WP2")
    none_description: str = Field(
        default="Dokument innego rodzaju niż wszystkie powyższe.",
        description="opis opcji „żaden z powyższych” w klasyfikacji",
    )
    none_margin: float = Field(
        default=0.35,
        ge=0,
        le=1,
        description="negatyw tylko wtedy, gdy p(żaden) przewyższa najlepszy typ o więcej niż margines",
    )
    max_text_chars: int = Field(default=4000, ge=200, description="tekst do klasyfikacji")
    uncertain: UncertainConfig = UncertainConfig()


class LlmConfig(_Strict):
    enabled: bool = False
    api: Literal["openai", "ollama"] = Field(
        default="openai",
        description="openai: /v1/chat/completions; ollama: /api/chat (pozwala ustawić num_ctx)",
    )
    base_url: str | None = Field(
        default=None, description="adres API; ${ZMIENNA} jest rozwijana ze środowiska (.env)"
    )
    api_key_env: str = "LLM_API_KEY"
    model: str | None = None
    params_billion: float | None = None
    license: str | None = None
    provider: str | None = None
    region: str | None = None
    json_mode: Literal["schema", "object", "none"] = "object"
    temperature: float = Field(default=0.0, ge=0)
    num_ctx: int | None = Field(
        default=None,
        ge=512,
        description="okno kontekstu (tylko api: ollama); bez tego Ollama obcina prompt",
    )
    max_text_chars: int = Field(
        default=16000, ge=500, description="limit znaków tekstu dokumentu w jednym zapytaniu"
    )
    timeout_s: float = Field(default=60, gt=0)
    max_retries: int = Field(default=3, ge=0)
    cache_dir: str | None = ".cache/llm"

    @model_validator(mode="after")
    def _required_when_enabled(self) -> LlmConfig:
        if self.enabled and not (self.base_url and self.model):
            raise ValueError("llm.enabled wymaga base_url i model")
        return self


class OcrQualityConfig(_Strict):
    common_words: list[str] = Field(
        default=[],
        description="częste słowa języka dokumentów; ich udział podnosi ocenę jakości tekstu (README 5.2)",
    )


class OcrCorrection(_Strict):
    pattern: str = Field(description="regex błędu OCR")
    replacement: str = Field(description="poprawny zapis (może używać grup \\1)")


class OcrTesseractConfig(_Strict):
    """Lokalny Tesseract przez ``tesserocr`` (wheel z bibliotekami, bez instalacji systemowej)."""

    lang: str = "pol"
    data_dir: str = Field(default=".cache/tessdata", description="katalog z <lang>.traineddata")
    data_url: str | None = Field(
        default=None, description="skąd pobrać <lang>.traineddata, gdy brak go w data_dir"
    )
    data_sha256: str | None = Field(default=None, description="suma kontrolna pobranego pliku")
    psm: int = Field(default=3, ge=0, le=13, description="tryb segmentacji strony Tesseracta")


class OcrEndpointConfig(_Strict):
    """Model OCR typu VLM za API zgodnym z OpenAI (np. vLLM z LightOnOCR)."""

    base_url: str | None = None
    api_key_env: str = "OCR_API_KEY"
    model: str | None = None
    revision: str | None = Field(default=None, description="commit modelu na Hugging Face")
    params_billion: float | None = None
    license: str | None = None
    provider: str | None = None
    region: str | None = None
    timeout_s: float = Field(default=180, gt=0)
    max_retries: int = Field(default=3, ge=0)
    max_side_px: int | None = Field(
        default=1540,
        ge=256,
        description="dłuższy bok obrazu wysyłanego do modelu (karta LightOnOCR: 1540 px); większy "
        "render zmniejszamy w kliencie, żeby Tesseract jako zapas dostał pełną rozdzielczość",
    )
    max_tokens: int = Field(default=4096, ge=1)
    temperature: float = Field(default=0.2, ge=0)
    top_p: float = Field(default=0.9, gt=0, le=1)
    seed: int | None = 0


class OcrConfig(_Strict):
    """Silnik OCR i routing stron (README 5.2, ADR-2)."""

    enabled: bool = False
    backend: Literal["tesseract", "endpoint"] = Field(
        default="tesseract",
        description="tesseract: lokalnie na CPU; endpoint: model VLM za API zgodnym z OpenAI",
    )
    fallback: Literal["tesseract"] | None = Field(
        default=None,
        description="przy backend: endpoint: OCR lokalny, gdy endpoint nie odpowiada albo zwraca "
        "pusty tekst; po pierwszej awarii endpointu reszta przebiegu idzie już tylko lokalnie",
    )
    cache_dir: str | None = ".cache/ocr"
    concurrency: int = Field(default=4, ge=1, description="strony OCR-owane równolegle")
    dpi: int = Field(default=300, ge=72, le=600)
    max_side_px: int = Field(default=3508, ge=256, description="dłuższy bok obrazu strony")
    min_chars_per_page: int = Field(
        default=100, ge=0, description="mniej znaków na stronie-skanie → OCR"
    )
    min_quality: float = Field(
        default=0.3, ge=0, le=1, description="gorsza jakość tekstu → OCR albo próba obrotu"
    )
    scan_image_coverage: float = Field(
        default=0.6, gt=0, le=1, description="udział powierzchni strony pod obrazami: skan"
    )
    scanned_page_policy: Literal["reocr", "keep_text_layer"] = Field(
        default="reocr", description="co zrobić z warstwą tekstową skanera na stronie-skanie"
    )
    try_rotations: bool = True
    rotation_confidence: float = Field(
        default=0.5,
        ge=0,
        le=1,
        description="pewność OCR strony poniżej progu → próbuj obrotów (odwrócona strona daje śmieci o wysokiej „jakości”)",
    )
    split_on_loop: bool = True
    low_confidence: float = Field(
        default=0.8, ge=0, le=1, description="pewność OCR strony poniżej progu → flaga"
    )
    quality: OcrQualityConfig = OcrQualityConfig()
    grounding_similarity: float = Field(
        default=0.8,
        gt=0,
        le=1,
        description="dla tekstu z OCR: minimalne podobieństwo wartości do fragmentu tekstu (cyfry ściśle)",
    )
    corrections: list[OcrCorrection] = Field(
        default=[], description="poprawki typowych błędów OCR stosowane do tekstu stron z OCR"
    )
    tesseract: OcrTesseractConfig = OcrTesseractConfig()
    endpoint: OcrEndpointConfig = OcrEndpointConfig()

    @model_validator(mode="after")
    def _backend_settings(self) -> OcrConfig:
        endpoint_ready = self.endpoint.base_url and self.endpoint.model
        if self.enabled and self.backend == "endpoint" and not endpoint_ready:
            raise ValueError("ocr.backend: endpoint wymaga ocr.endpoint.base_url i model")
        if self.tesseract.data_url and not self.tesseract.data_sha256:
            raise ValueError("ocr.tesseract.data_url wymaga data_sha256")
        return self


class ScoringConfig(_Strict):
    checksum_weight: float = Field(default=0.0, ge=0)


class AppConfig(_Strict):
    negative_output: Literal["empty_object", "empty_file", "none"] = "empty_object"
    locale: str = "pl"
    decision: DecisionConfig = DecisionConfig()
    llm: LlmConfig = LlmConfig()
    ocr: OcrConfig = OcrConfig()
    scoring: ScoringConfig = ScoringConfig()


# --- ścieżki pól -------------------------------------------------------------


@dataclass(frozen=True)
class PathPart:
    key: str
    is_list: bool


def parse_path(path: str) -> tuple[PathPart, ...]:
    """``"a[].b.c"`` → (a, lista), (b), (c). Rzuca ``ValueError`` przy złej gramatyce."""
    if not _PATH_RE.match(path):
        raise ValueError(f"niepoprawna ścieżka {path!r}")
    return tuple(PathPart(seg.removesuffix("[]"), seg.endswith("[]")) for seg in path.split("."))


def list_prefixes(path: str) -> tuple[str, ...]:
    """Prefiksy list w ścieżce: ``"a[].b[].c"`` → ``("a[]", "a[].b[]")``."""
    out, acc = [], []
    for seg in path.split("."):
        acc.append(seg)
        if seg.endswith("[]"):
            out.append(".".join(acc))
    return tuple(out)


def container_prefixes(path: str) -> tuple[str, ...]:
    """Wszystkie obiekty nadrzędne liścia: ``"a[].b.c"`` → ``("a[]", "a[].b")``."""
    segs = path.split(".")
    return tuple(".".join(segs[:i]) for i in range(1, len(segs)))


def expand_macros(pattern: str, macros: Mapping[str, str], _depth: int = 0) -> str:
    """Wstawia makra ``{{NAZWA}}`` z ``config/patterns.yaml``. Nieznane makro: ``KeyError``."""
    if _depth > 10:
        raise ValueError("zbyt głębokie zagnieżdżenie makr (cykl?)")

    def sub(m: re.Match[str]) -> str:
        return expand_macros(macros[m.group(1)], macros, _depth + 1)

    return _MACRO_RE.sub(sub, pattern)


# --- drzewo struktury JSON ---------------------------------------------------


@dataclass
class _ObjNode:
    children: dict[str, _ObjNode | _ListNode | None]  # None = liść


@dataclass
class _ListNode:
    prefix: str
    item: _ObjNode


def _build_tree(fields: tuple[FieldSpec, ...], errors: list[str], where: str) -> _ObjNode:
    root = _ObjNode({})
    for f in fields:
        try:
            parts = parse_path(f.path)
        except ValueError as e:
            errors.append(f"{where}: {e}")
            continue
        if parts[-1].is_list:
            errors.append(f"{where}: pole {f.path}: lista wartości prostych nie jest obsługiwana")
            continue
        node, acc = root, []
        for i, part in enumerate(parts):
            acc.append(part.key + ("[]" if part.is_list else ""))
            last = i == len(parts) - 1
            existing = node.children.get(part.key, ...)
            if last:
                if existing is not ...:
                    errors.append(
                        f"{where}: pole {f.path}: ścieżka już istnieje albo jest obiektem"
                    )
                else:
                    node.children[part.key] = None
                break
            if existing is ...:
                child: _ObjNode | _ListNode = (
                    _ListNode(".".join(acc), _ObjNode({})) if part.is_list else _ObjNode({})
                )
                node.children[part.key] = child
            elif existing is None or isinstance(existing, _ListNode) != part.is_list:
                errors.append(
                    f"{where}: pole {f.path}: '{part.key}' raz jest liściem/listą, raz obiektem"
                )
                break
            else:
                child = existing
            node = child.item if isinstance(child, _ListNode) else child
    return root


def _skeleton(node: _ObjNode, lists: Mapping[str, ListSpec]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, child in node.children.items():
        if child is None:
            out[key] = None
        elif isinstance(child, _ListNode):
            spec = lists.get(child.prefix, ListSpec())
            out[key] = [_skeleton(child.item, lists) for _ in range(spec.min_items)]
        else:
            out[key] = _skeleton(child, lists)
    return out


# --- obiekty rejestru --------------------------------------------------------


@dataclass(frozen=True)
class Dictionary:
    spec: DictionaryModel
    source: Path

    @property
    def id(self) -> str:
        return self.spec.id

    def value(self, key: int | str) -> str | None:
        return next((e.value for e in self.spec.entries if e.key == key), None)

    def keys(self) -> tuple[int | str, ...]:
        return tuple(e.key for e in self.spec.entries)


@dataclass(frozen=True)
class DocType:
    spec: DocTypeModel
    source: Path
    _tree: _ObjNode

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def label(self) -> str:
        return self.spec.label

    @property
    def version(self) -> int:
        return self.spec.version

    @property
    def fields(self) -> tuple[FieldSpec, ...]:
        return self.spec.fields

    @property
    def classification(self) -> ClassificationSpec:
        c = self.spec.classification
        return ClassificationSpec(
            c.description, c.not_this, tuple(c.keywords), c.require_any, c.reject_if, c.accept_if
        )

    def field(self, path: str) -> FieldSpec:
        return next(f for f in self.spec.fields if f.path == path)

    def skeleton(self) -> dict[str, Any]:
        """Pełna struktura JSON z ``null`` w liściach i ``min_items`` elementami list (README 4.2)."""
        return copy.deepcopy(_skeleton(self._tree, self.spec.lists))


@dataclass(frozen=True)
class Registry:
    types: dict[str, DocType]  # kolejność = kolejność plików
    dictionaries: dict[str, Dictionary]
    macros: dict[str, str]
    config_hash: str
    config_dir: Path


# --- ładowanie ---------------------------------------------------------------


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader, który zgłasza powtórzony klucz zamiast go nadpisywać."""


def _construct_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> Any:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"powtórzony klucz {key!r}", key_node.start_mark
            )
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _read_yaml(path: Path, errors: list[str]) -> Any:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as e:
        errors.append(f"{path.name}: {e}")
        return None


def _parse[M: BaseModel](model: type[M], data: Any, where: str, errors: list[str]) -> M | None:
    try:
        return model.model_validate(data if data is not None else {})
    except ValidationError as e:
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "(całość)"
            errors.append(f"{where}: {loc}: {err['msg']}")
        return None


def _yaml_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.yaml") if p.is_file())


def _config_hash(config_dir: Path) -> str:
    """sha256 kanonicznej postaci wszystkich YAML-i (komentarze i formatowanie nie zmieniają hasha)."""
    canonical = {}
    for p in sorted(config_dir.rglob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        canonical[p.relative_to(config_dir).as_posix()] = data
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load(config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[AppConfig, Registry]:
    """Wczytuje i waliduje cały ``config/``. Przy błędach rzuca ``ConfigError`` z pełną listą."""
    config_dir = Path(config_dir)
    errors: list[str] = []

    app = _parse(AppConfig, _read_yaml(config_dir / "app.yaml", errors), "app.yaml", errors)

    macros: dict[str, str] = {}
    patterns_file = config_dir / "patterns.yaml"
    if patterns_file.exists():
        pm = _parse(PatternsModel, _read_yaml(patterns_file, errors), "patterns.yaml", errors)
        macros = dict(pm.macros) if pm else {}

    dictionaries: dict[str, Dictionary] = {}
    for p in _yaml_files(config_dir / "dictionaries"):
        dm = _parse(DictionaryModel, _read_yaml(p, errors), p.name, errors)
        if dm is None:
            continue
        if dm.id in dictionaries:
            errors.append(f"{p.name}: powtórzone id słownika {dm.id!r}")
        dictionaries[dm.id] = Dictionary(dm, p)

    types: dict[str, DocType] = {}
    type_files = _yaml_files(config_dir / "document_types")
    if not type_files:
        errors.append("document_types/: brak plików typów dokumentów")
    for p in type_files:
        tm = _parse(DocTypeModel, _read_yaml(p, errors), p.name, errors)
        if tm is None:
            continue
        if tm.id in types:
            errors.append(f"{p.name}: powtórzone id typu {tm.id!r}")
        tree = _build_tree(tm.fields, errors, p.name)
        types[tm.id] = DocType(tm, p, tree)

    for d in dictionaries.values():
        errors.extend(_check_dictionary(d))
    for dt in types.values():
        errors.extend(_check_doctype(dt, dictionaries, macros))

    if errors or app is None:
        raise ConfigError(errors)
    registry = Registry(types, dictionaries, macros, _config_hash(config_dir), config_dir)
    return app, registry


# --- reguły semantyczne (README 6.3) -----------------------------------------


def _check_dictionary(d: Dictionary) -> Iterator[str]:
    where = d.source.name
    py_type = int if d.spec.key_type == "int" else str
    keys = [e.key for e in d.spec.entries]
    for k in keys:
        if type(k) is not py_type:
            yield f"{where}: klucz {k!r} nie jest typu {d.spec.key_type}"
    if len(set(keys)) != len(keys):
        yield f"{where}: powtórzone klucze"
    values = [e.value for e in d.spec.entries]
    if len(set(values)) != len(values):
        yield f"{where}: powtórzone wartości"


def _compile(
    pattern: str, macros: Mapping[str, str], where: str
) -> tuple[re.Pattern[str] | None, str | None]:
    try:
        return re.compile(expand_macros(pattern, macros)), None
    except KeyError as e:
        return None, f"{where}: nieznane makro {e.args[0]!r}"
    except (re.error, ValueError) as e:
        return None, f"{where}: niepoprawny regex: {e}"


def _check_doctype(
    dt: DocType, dictionaries: Mapping[str, Dictionary], macros: Mapping[str, str]
) -> Iterator[str]:
    spec, src = dt.spec, dt.source.name
    fields = spec.fields
    paths = [f.path for f in fields]
    by_path = {f.path: f for f in fields}

    for key in ("require_any", "reject_if", "accept_if"):
        for k, pat in enumerate(getattr(spec.classification, key)):
            _, err = _compile(pat, macros, f"{src}: classification.{key}[{k}]")
            if err:
                yield err

    # unikalność ścieżek
    seen: set[str] = set()
    for p in paths:
        if p in seen:
            yield f"{src}: powtórzone pole {p}"
        seen.add(p)

    # pola o wspólnym prefiksie stoją obok siebie (jednoznaczna kolejność kluczy)
    positions: dict[str, list[int]] = {}
    for i, p in enumerate(paths):
        for prefix in container_prefixes(p):
            positions.setdefault(prefix, []).append(i)
    for prefix, idx in positions.items():
        if idx[-1] - idx[0] + 1 != len(idx):
            yield f"{src}: pola z prefiksem {prefix!r} muszą stać obok siebie"

    # listy: każdy prefiks [] ma wpis w `lists` i odwrotnie
    used_lists = {lp for p in paths if _PATH_RE.match(p) for lp in list_prefixes(p)}
    for lp in sorted(used_lists - set(spec.lists)):
        yield f"{src}: lista {lp!r} nie ma wpisu w 'lists'"
    for lp, ls in spec.lists.items():
        if lp not in used_lists:
            yield f"{src}: lists.{lp}: żadne pole nie należy do tej listy"
        if ls.max_items is not None and ls.min_items > ls.max_items:
            yield f"{src}: lists.{lp}: min_items > max_items"
        if ls.segment is not None and ls.segment not in spec.segments:
            yield f"{src}: lists.{lp}: nieznany segment {ls.segment!r}"
        for fs in ls.foreign_segments:
            if fs not in spec.segments:
                yield f"{src}: lists.{lp}.foreign_segments: nieznany segment {fs!r}"

    # zakresy stron
    for where, pages in [("text.pages", spec.text.pages)] + [
        (f"segments.{k}.pages", s.pages) for k, s in spec.segments.items()
    ]:
        if pages is not None:
            start, end = pages
            if start < 1 or (end is not None and end < start):
                yield f"{src}: {where}: niepoprawny zakres stron {list(pages)}"

    # segmenty: regexy i acykliczność `within`
    for sid, seg in spec.segments.items():
        if not re.fullmatch(_ID_RE, sid):
            yield f"{src}: segments.{sid}: niepoprawne id segmentu"
        ends = (seg.end,) if isinstance(seg.end, str) else (seg.end or ())
        for label, pat in [("start", seg.start), ("split", seg.split), *[("end", e) for e in ends]]:
            if pat is not None:
                _, err = _compile(pat, macros, f"{src}: segments.{sid}.{label}")
                if err:
                    yield err
        if seg.within is not None and seg.within not in spec.segments:
            yield f"{src}: segments.{sid}.within: nieznany segment {seg.within!r}"
        chain, cur = {sid}, seg.within
        while cur is not None and cur in spec.segments:
            if cur in chain:
                yield f"{src}: segments.{sid}.within: cykl"
                break
            chain.add(cur)
            cur = spec.segments[cur].within

    # pola
    derived_edges: dict[str, str] = {}
    for f in fields:
        where = f"{src}: pole {f.path}"
        if f.type not in VALUE_TYPES:
            yield f"{where}: nieznany typ {f.type!r} (dostępne: {', '.join(sorted(VALUE_TYPES))})"
        if f.options is not None and f.dictionary is not None:
            yield f"{where}: podaj options albo dictionary, nie oba"
        if f.type == "enum" and f.options is None and f.dictionary is None:
            yield f"{where}: typ enum wymaga options albo dictionary"
        if f.options is not None:
            want = int if f.type == "int" else str
            bad = [k for k in f.options if type(k) is not want]
            if bad:
                yield f"{where}: klucze options {bad!r} nie pasują do typu {f.type}"
        if f.dictionary is not None:
            d = dictionaries.get(f.dictionary)
            if d is None:
                yield f"{where}: nieznany słownik {f.dictionary!r}"
            elif (d.spec.key_type == "int") != (f.type == "int"):
                yield f"{where}: klucze słownika {d.id!r} ({d.spec.key_type}) nie pasują do typu {f.type}"
        if f.segment is not None and f.segment not in spec.segments:
            yield f"{where}: nieznany segment {f.segment!r}"
        if f.null_unless is not None and f.null_unless.min_items is not None:
            lp = f.null_unless.min_items.list_
            if lp not in spec.lists:
                yield f"{where}: null_unless: nieznana lista {lp!r}"
        eq = f.null_unless.equals if f.null_unless is not None else None
        if eq is not None and eq.field not in {x.path for x in spec.fields}:
            yield f"{where}: null_unless.equals: nieznane pole {eq.field!r}"
        if f.differs_from is not None:
            if f.differs_from not in {x.path for x in spec.fields}:
                yield f"{where}: differs_from: nieznane pole {f.differs_from!r}"
            elif f.differs_from == f.path:
                yield f"{where}: differs_from wskazuje to samo pole"

        kinds = [m.kind for m in f.methods]
        for m in f.methods:
            if m.regex is not None:
                rx, err = _compile(m.regex.pattern, macros, f"{where}: regex")
                if err:
                    yield err
                elif (
                    rx is not None and m.regex.value is None and m.regex.group not in rx.groupindex
                ):
                    yield f"{where}: regex nie ma grupy nazwanej {m.regex.group!r}"
                if m.regex.reject_line is not None:
                    _, err = _compile(m.regex.reject_line, macros, f"{where}: reject_line")
                    if err:
                        yield err
            if m.regex is not None and m.regex.all_pages and "[]" in f.path:
                yield f"{where}: regex.all_pages działa tylko w polu spoza list"
            if m.llm is not None and not f.description:
                yield f"{where}: metoda llm wymaga description"
            if m.choice is not None:
                if f.options is None and f.dictionary is None:
                    yield f"{where}: choice wymaga options albo dictionary w polu"
                ov = m.choice.override
                named = [("choice.context", c) for c in m.choice.contexts]
                if ov is not None:
                    named.append(("choice.override.context", ov.context))
                for label, ctx in named:
                    if ctx.segment is not None and ctx.segment not in spec.segments:
                        yield f"{where}: {label}: nieznany segment {ctx.segment!r}"
                    if ctx.regex is not None:
                        _, err = _compile(ctx.regex, macros, f"{where}: {label}.regex")
                        if err:
                            yield err
                if ov is not None:
                    allowed: set[int | str] = set(f.options or ())
                    if f.dictionary in dictionaries:
                        allowed |= set(dictionaries[f.dictionary].keys())
                    for o in ov.options:
                        if o not in allowed:
                            yield f"{where}: choice.override.options: {o!r} spoza opcji pola"
            if m.derived is not None:
                der = m.derived
                if der.kind == "lookup":
                    if der.lookup not in dictionaries:
                        yield f"{where}: derived.lookup: nieznany słownik {der.lookup!r}"
                    if len(kinds) > 1:
                        yield f"{where}: pole z derived.lookup nie może mieć innych metod"
                    if f.type not in ("string", "enum"):
                        yield f"{where}: derived.lookup zwraca tekst, a typ pola to {f.type}"
                src_path = der.source
                if src_path is not None:
                    if src_path not in by_path:
                        yield f"{where}: derived: nieznane pole źródłowe {src_path!r}"
                    elif not set(list_prefixes(src_path)) <= set(list_prefixes(f.path)):
                        yield f"{where}: derived: pole źródłowe {src_path!r} leży w innej liście"
                    else:
                        derived_edges[f.path] = src_path

    # acykliczność zależności derived
    for start in derived_edges:
        cur, visited = start, {start}
        while cur in derived_edges:
            cur = derived_edges[cur]
            if cur in visited:
                yield f"{src}: cykl zależności derived przez pole {start}"
                break
            visited.add(cur)


# --- JSON Schema i CLI -------------------------------------------------------

SCHEMA_MODELS: dict[str, type[BaseModel]] = {
    "document_type": DocTypeModel,
    "dictionary": DictionaryModel,
    "patterns": PatternsModel,
    "app": AppConfig,
}


def json_schemas() -> dict[str, dict[str, Any]]:
    """JSON Schema plików configu (podpowiedzi w edytorze; walidację robi ``load``)."""
    return {name: m.model_json_schema(by_alias=True) for name, m in SCHEMA_MODELS.items()}


def write_schemas(config_dir: Path = DEFAULT_CONFIG_DIR) -> list[Path]:
    out_dir = config_dir / "schema"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, schema in json_schemas().items():
        path = out_dir / f"{name}.schema.json"
        path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m odwolania2json.registry", description=__doc__)
    ap.add_argument("config_dir", nargs="?", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument(
        "--write-schema", action="store_true", help="zapisz config/schema/*.schema.json"
    )
    args = ap.parse_args(argv)
    if args.write_schema:
        for p in write_schemas(args.config_dir):
            print(f"zapisano {p}")
    try:
        _, reg = load(args.config_dir)
    except ConfigError as e:
        print(f"Config niepoprawny ({len(e.errors)} błędów):", file=sys.stderr)
        for err in e.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Config poprawny. config_hash={reg.config_hash[:12]}")
    for dt in reg.types.values():
        print(f"  typ {dt.id} v{dt.version}: {len(dt.fields)} pól ({dt.source.name})")
    for d in reg.dictionaries.values():
        print(f"  słownik {d.id}: {len(d.spec.entries)} pozycji")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
