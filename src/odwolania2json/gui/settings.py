"""Ustawienia GUI: które typy wykrywać i jakim opisem (promptem) przedstawić je modelowi. WP9.

Ustawienia nie zmieniają plików w ``config/``. Leżą w ``<workdir>/settings.json`` i GUI
nakłada je w pamięci na rejestr wczytany z configu:

- typ wyłączony znika z rejestru, więc klasyfikator nie oferuje go modelowi decyzyjnemu;
- ``label`` i ``prompt`` typu zastępują ``label`` oraz ``description`` + ``not_this`` z YAML-a.
  Model decyzyjny dostaje dla typu kryterium ``"{label}. {prompt}"`` (``llm/basal_client.py``).
  Domyślny prompt składa się z ``description`` i ``not_this`` tak samo jak w
  ``classify.options``, więc bez zmian w ustawieniach klasyfikacja jest identyczna jak w CLI;
- ``none_prompt`` zastępuje ``decision.none_description`` (opcja „żaden z powyższych”);
- ``name`` to nazwa typu wyświetlana w GUI (domyślnie z ``gui/names.json``, inaczej ``label``).
  Nie trafia do modelu.

Reguły z configu (``require_any``, ``reject_if``, ``accept_if``), słowa kluczowe i pola
ekstrakcji zostają bez zmian.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
from pathlib import Path
from typing import Any

from ..classify import QUESTION
from ..models import NONE_OPTION_ID
from ..registry import AppConfig, DocType, Registry
from .doctypes import FIELD_TYPES, is_gui_made

log = logging.getLogger(__name__)

NONE_LABEL = "Żaden z powyższych"
NAMES_FILE = Path(__file__).with_name("names.json")


def _display_names() -> dict[str, str]:
    try:
        raw = json.loads(NAMES_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if not k.startswith("_") and isinstance(v, str) and v}


class SettingsError(ValueError):
    """Niepoprawne ustawienia z GUI (komunikat dla użytkownika)."""


def default_prompt(dt: DocType) -> str:
    """Opis typu dla modelu decyzyjnego, złożony jak w ``classify.options``."""
    c = dt.spec.classification
    text = " ".join(c.description.split())
    if c.not_this:
        text += " To NIE jest: " + " ".join(c.not_this.split())
    return text


def criterion(label: str, prompt: str) -> str:
    """Kryterium opcji wysyłane do modelu decyzyjnego (jak w ``BasalDecisionClient``)."""
    return f"{label}. {prompt}".strip(" .") if prompt else label


class GuiSettings:
    def __init__(self, path: Path, cfg: AppConfig, registry: Registry) -> None:
        self.path = Path(path)
        self.base_cfg, self.base_registry = cfg, registry
        self._lock = threading.Lock()
        self._data = self._defaults()
        if self.path.is_file():
            try:
                self._data = self._validate(json.loads(self.path.read_text("utf-8")))
            except (OSError, ValueError) as exc:  # zepsuty plik: domyślne, nie blokujemy GUI
                log.warning("GUI: pomijam ustawienia %s (%s)", self.path, exc)

    # --- odczyt ---------------------------------------------------------------

    def _defaults(self) -> dict[str, Any]:
        names = _display_names()
        return {
            "types": {
                dt.id: {
                    "enabled": True,
                    "name": names.get(dt.id, dt.label),
                    "label": dt.label,
                    "prompt": default_prompt(dt),
                }
                for dt in self.base_registry.types.values()
            },
            "none_prompt": " ".join(self.base_cfg.decision.none_description.split()),
        }

    def public(self) -> dict[str, Any]:
        """Ustawienia dla GUI razem z wartościami domyślnymi z configu."""
        defaults = self._defaults()
        with self._lock:
            data = json.loads(json.dumps(self._data))
        return {
            "question": QUESTION,
            "none": {
                "id": NONE_OPTION_ID,
                "label": NONE_LABEL,
                "prompt": data["none_prompt"],
                "default_prompt": defaults["none_prompt"],
            },
            "types": [
                {
                    "id": tid,
                    **data["types"][tid],
                    "default_name": defaults["types"][tid]["name"],
                    "default_label": defaults["types"][tid]["label"],
                    "default_prompt": defaults["types"][tid]["prompt"],
                    "source": dt.source.name,
                    "fields": len(dt.fields),
                    "custom": is_gui_made(dt.source),  # utworzony w GUI: można usunąć
                }
                for tid, dt in self.base_registry.types.items()
            ],
            "field_types": [{"id": k, "label": v} for k, v in FIELD_TYPES.items()],
            "saved": self.path.is_file(),
        }

    def labels(self) -> dict[str, str]:
        with self._lock:
            return {tid: t["name"] for tid, t in self._data["types"].items()}

    # --- zmiana ---------------------------------------------------------------

    def _validate(self, raw: Any) -> dict[str, Any]:
        """Pełne ustawienia z wejścia: nieznane typy pomijamy, brakujące biorą wartości domyślne."""
        if not isinstance(raw, dict):
            raise SettingsError("ustawienia muszą być obiektem JSON")
        out = self._defaults()
        types_in = raw.get("types", {})
        if isinstance(types_in, list):  # format z GUI: lista jak w public()
            types_in = {t.get("id"): t for t in types_in if isinstance(t, dict)}
        if not isinstance(types_in, dict):
            raise SettingsError("„types” musi być listą albo obiektem")
        for tid, t in types_in.items():
            if tid not in out["types"] or not isinstance(t, dict):
                continue
            cur = out["types"][tid]
            if "enabled" in t:
                cur["enabled"] = bool(t["enabled"])
            for key in ("name", "label", "prompt"):
                if key in t:
                    if not isinstance(t[key], str):
                        raise SettingsError(f"{tid}.{key}: oczekiwany tekst")
                    cur[key] = t[key].strip()
            if not cur["label"] or not cur["name"]:
                raise SettingsError(f"typ {tid}: nazwa nie może być pusta")
            if cur["enabled"] and not cur["prompt"]:
                raise SettingsError(f"typ {tid}: włączony typ potrzebuje promptu")
        if "none_prompt" in raw:
            if not isinstance(raw["none_prompt"], str):
                raise SettingsError("none_prompt: oczekiwany tekst")
            out["none_prompt"] = raw["none_prompt"].strip()
        if not any(t["enabled"] for t in out["types"].values()):
            raise SettingsError("włącz co najmniej jeden typ dokumentu")
        return out

    def update(self, raw: Any) -> None:
        data = self._validate(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        with self._lock:
            self._data = data

    def reset(self) -> None:
        self.path.unlink(missing_ok=True)
        with self._lock:
            self._data = self._defaults()

    # --- zastosowanie ---------------------------------------------------------

    def apply(self) -> tuple[AppConfig, Registry]:
        """Config i rejestr z nałożonymi ustawieniami (oryginały zostają nietknięte)."""
        with self._lock:
            data = json.loads(json.dumps(self._data))
        types: dict[str, DocType] = {}
        for tid, dt in self.base_registry.types.items():
            s = data["types"][tid]
            if not s["enabled"]:
                continue
            if s["label"] == dt.label and s["prompt"] == default_prompt(dt):
                types[tid] = dt  # bez zmian: dokładnie ten sam obiekt co w CLI
                continue
            cls = dt.spec.classification.model_copy(
                update={"description": s["prompt"], "not_this": None}
            )
            spec = dt.spec.model_copy(update={"label": s["label"], "classification": cls})
            types[tid] = dataclasses.replace(dt, spec=spec)
        registry = dataclasses.replace(self.base_registry, types=types)
        cfg = self.base_cfg
        if data["none_prompt"] != " ".join(cfg.decision.none_description.split()):
            decision = cfg.decision.model_copy(update={"none_description": data["none_prompt"]})
            cfg = cfg.model_copy(update={"decision": decision})
        return cfg, registry
