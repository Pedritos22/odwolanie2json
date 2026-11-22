"""Nowe typy dokumentów dodawane z GUI (WP9): formularz → plik YAML w ``config/document_types/``.

Plik ma ten sam format co typy pisane ręcznie (README 6), więc nowy typ działa też w CLI.
Przed przyjęciem przechodzi te same kontrole co przy starcie (``registry.load``); przy błędzie
plik znika, a rejestr zostaje bez zmian. Z GUI można usunąć tylko plik, który GUI utworzyło
(znacznik ``GUI_MARK`` w pierwszej linii), nigdy typ z repozytorium.

Pola nie mają metod, więc wyciąga je LLM według opisu (``extract/schema.llm_kind``), a wartość
przechodzi normalizację i walidację swojego typu (``normalize/values.NORMALIZERS``).
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from ..normalize.values import NORMALIZERS
from ..registry import ConfigError, Registry, load

GUI_MARK = "# Typ dokumentu utworzony w GUI (odwolania2json.gui)."

FIELD_TYPES_FILE = Path(__file__).with_name("field_types.json")


def _field_types() -> dict[str, str]:
    """Typ wartości → etykieta w formularzu (``gui/field_types.json``), tylko typy z normalizacją."""
    try:
        raw = json.loads(FIELD_TYPES_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        raw = {}
    out = {k: v for k, v in raw.items() if k in NORMALIZERS and isinstance(v, str) and v}
    return out or {"string": "string"}


FIELD_TYPES: dict[str, str] = _field_types()

DEFAULT_PAGES = (1, 3)
_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*)*$")
_lock = threading.Lock()  # jeden zapis naraz: sprawdzenie id i zapis pliku są niepodzielne


class DocTypeError(ValueError):
    """Niepoprawny nowy typ (komunikat dla użytkownika)."""


def slug(text: str) -> str:
    """Identyfikator typu z nazwy: „Pismo procesowe” → ``pismo_procesowe``."""
    s = text.replace("ł", "l").replace("Ł", "L")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return f"typ_{s}" if s and not s[0].isalpha() else s


def is_gui_made(path: Path) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.readline().rstrip("\r\n") == GUI_MARK
    except OSError:
        return False


def _text(raw: dict[str, Any], key: str, what: str, *, required: bool = False) -> str:
    value = raw.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise DocTypeError(f"{what}: oczekiwany tekst")
    value = " ".join(value.split())
    if required and not value:
        raise DocTypeError(f"{what}: pole wymagane")
    return value


def _page(value: Any, what: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        page = int(value)
    except (TypeError, ValueError):
        raise DocTypeError(f"{what}: oczekiwany numer strony") from None
    if page < 1:
        raise DocTypeError(f"{what}: strony liczymy od 1")
    return page


def build(raw: Any) -> dict[str, Any]:
    """Treść pliku YAML typu z danych formularza (bez zapisu)."""
    if not isinstance(raw, dict):
        raise DocTypeError("nowy typ musi być obiektem JSON")
    name = _text(raw, "name", "nazwa typu", required=True)
    tid = _text(raw, "id", "identyfikator") or slug(name)
    if not _ID_RE.match(tid):
        raise DocTypeError(
            f"identyfikator {tid!r}: tylko małe litery bez polskich znaków, cyfry i _, "
            "na początku litera"
        )
    classification: dict[str, Any] = {
        "description": _text(raw, "description", "opis typu", required=True)
    }
    not_this = _text(raw, "not_this", "czym to nie jest")
    if not_this:
        classification["not_this"] = not_this
    keywords = raw.get("keywords") or []
    if isinstance(keywords, str):
        keywords = keywords.split(",")
    if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
        raise DocTypeError("słowa kluczowe: oczekiwana lista tekstów")
    keywords = [" ".join(k.split()) for k in keywords if k.strip()]
    if keywords:
        classification["keywords"] = keywords

    first = _page(raw.get("page_from"), "strona od") or DEFAULT_PAGES[0]
    last = _page(raw.get("page_to"), "strona do")
    if last is not None and last < first:
        raise DocTypeError("strona do: nie może być przed stroną od")

    fields_in = raw.get("fields")
    if not isinstance(fields_in, list) or not fields_in:
        raise DocTypeError("dodaj co najmniej jedno pole do wyciągnięcia")
    fields, seen = [], set()
    for i, f in enumerate(fields_in, 1):
        if not isinstance(f, dict):
            raise DocTypeError(f"pole {i}: oczekiwany obiekt")
        path = _text(f, "path", f"pole {i}, ścieżka", required=True).replace(" ", "")
        if not _PATH_RE.match(path):
            raise DocTypeError(
                f"pole {i}: ścieżka {path!r} to nazwy rozdzielone kropkami, "
                "np. Pismo.data_pisma (litery bez polskich znaków, cyfry, _ i -)"
            )
        if path in seen:
            raise DocTypeError(f"pole {i}: ścieżka {path!r} się powtarza")
        seen.add(path)
        vtype = f.get("type") or "string"
        if vtype not in FIELD_TYPES:
            raise DocTypeError(f"pole {i}: nieznany typ wartości {vtype!r}")
        desc = _text(f, "description", f"pole {i}, opis", required=True)
        fields.append({"path": path, "type": vtype, "description": desc})

    return {
        "id": tid,
        "version": 1,
        "label": name,
        "classification": classification,
        "text": {"pages": [first, last]},
        "fields": fields,
    }


def _yaml_text(spec: dict[str, Any]) -> str:
    return (
        f"{GUI_MARK}\n"
        "# Format jak w README 6. Kolejność pól = kolejność kluczy w JSON. Pola bez metod wyciąga\n"
        "# LLM według opisu. Usunięcie: przycisk „usuń typ” w GUI albo skasowanie tego pliku.\n\n"
        + yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=100)
    )


def create(registry: Registry, raw: Any) -> tuple[str, Registry]:
    """Zapisuje nowy typ i zwraca jego id oraz rejestr wczytany od nowa z ``config/``."""
    spec = build(raw)
    tid = spec["id"]
    with _lock:
        if tid in registry.types:
            raise DocTypeError(f"typ {tid!r} już istnieje: wybierz inny identyfikator")
        path = registry.config_dir / "document_types" / f"{tid}.yaml"
        if path.exists():
            raise DocTypeError(f"plik {path.name} już istnieje: wybierz inny identyfikator")
        path.write_text(_yaml_text(spec), encoding="utf-8")
        try:
            _, new = load(registry.config_dir)
        except ConfigError as exc:
            path.unlink(missing_ok=True)
            mine = [e for e in exc.errors if path.name in e] or exc.errors
            raise DocTypeError("; ".join(e.replace(f"{path.name}: ", "") for e in mine)) from exc
    return tid, new


def delete(registry: Registry, tid: str) -> Registry:
    """Usuwa typ utworzony w GUI i zwraca rejestr wczytany od nowa."""
    with _lock:
        dt = registry.types.get(tid)
        if dt is None:
            raise KeyError(tid)
        if not is_gui_made(dt.source):
            raise DocTypeError(
                f"typ {tid!r} pochodzi z configu repozytorium: w GUI można go tylko wyłączyć"
            )
        backup = dt.source.read_bytes()
        dt.source.unlink()
        try:
            _, new = load(registry.config_dir)
        except ConfigError as exc:
            dt.source.write_bytes(backup)
            raise DocTypeError("; ".join(exc.errors)) from exc
    return new
