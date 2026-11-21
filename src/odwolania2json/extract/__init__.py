"""Krok 3 pipeline'u: kandydaci wartości dla każdego pola (README 5, 6). Własność: WP3.

Metody z configu: ``regex`` (pola poza listami), ``llm`` (jedno zapytanie na dokument,
schemat JSON z pól; pole bez metod też idzie do LLM) i ``derived`` (słownik, stała,
obecność innego pola). Każdy kandydat jest od razu znormalizowany i sprawdzony: format
oraz to, czy wartość występuje w tekście (Z2).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from ..models import (
    NONE_OPTION_ID,
    Candidate,
    Clients,
    DecisionUnavailable,
    Document,
    LLMUnavailable,
    Option,
)
from ..normalize.grounding import TextIndex, grounded
from ..normalize.values import checksum_ok, normalize
from ..registry import (
    AppConfig,
    ChoiceContext,
    ChoiceMethod,
    DocType,
    FieldSpec,
    Registry,
    expand_macros,
)
from .schema import Node, build_tree, field_guide, llm_kind, llm_schema

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """Jesteś systemem ekstrakcji danych z polskich dokumentów. Zwracasz wyłącznie JSON zgodny ze schematem.
Zasady:
1. Przepisuj wartości dosłownie z tekstu (nazwy, numery, tytuły), bez poprawiania i skracania.
2. Jeśli informacji nie ma w tekście, wpisz null. Nie zgaduj i nie wymyślaj.
3. Daty zapisuj jako RRRR-MM-DD.
4. Imiona i nazwiska osób podawaj w mianowniku, bez tytułów i funkcji (np. adw., r. pr., prezes).
5. Kwoty zapisuj jako liczby (np. 7500.00).
6. Numery identyfikacyjne i rachunków bankowych zapisuj jako same cyfry.
7. Listy zawierają tylko elementy opisane w tekście, w kolejności występowania.

Opis pól:
"""


def document_text(doc: Document, dt: DocType, max_chars: int) -> str:
    """Tekst stron z ``text.pages`` typu, przycięty do limitu znaków."""
    first, last = dt.spec.text.pages
    pages = [p for p in doc.pages if p.index + 1 >= first and (last is None or p.index + 1 <= last)]
    text = "\n\n".join(p.text.strip() for p in pages if p.text.strip())
    limit = min(max_chars, dt.spec.text.max_chars or max_chars)
    return text[:limit]


def _candidate(
    f: FieldSpec, raw: Any, method: str, index: TextIndex, instance: str | None = None
) -> Candidate:
    value = normalize(f.type, raw)
    notes: list[str] = []
    valid = value is not None
    if raw is not None and value is None:
        notes.append(f"niepoprawny format {f.type}: {raw!r}")
    if f.options and value is not None and value not in f.options:
        valid = False
        notes.append(f"wartość spoza opcji: {value!r}")
    if valid and f.compare == "long_string" and len(re.findall(r"[^\W_]+", str(value))) < 2:
        valid = False  # „Kwota”, „_ ;”: regex trafił w etykietę albo śmieci OCR
        notes.append("za krótka wartość dla długiego tekstu")
    if (
        valid
        and method != "derived"
        and not grounded(index, f.type, value, long_string=f.compare == "long_string")
    ):
        valid = False
        notes.append("brak w tekście dokumentu")
    if valid and (ok := checksum_ok(f.type, str(value))) is not None and not ok:
        notes.append("suma kontrolna niezgodna (tylko sygnał)")
    return Candidate(
        value=value,
        raw=None if raw is None else str(raw),
        method=method,
        page=None,
        valid=valid,
        notes=tuple(notes),
        instance=instance,
    )


def _flatten(node: Node, data: Any, prefix: str, out: dict[str, tuple[FieldSpec, Any]]) -> None:
    """Rozkłada odpowiedź LLM na konkretne ścieżki, np. ``a[0].b``."""
    for key, child in node.children.items():
        value = data.get(key) if isinstance(data, dict) else None
        path = f"{prefix}.{key}" if prefix else key
        if child.spec is not None:
            if llm_kind(child.spec):
                out[path] = (child.spec, value)
        elif child.is_list:
            items = value if isinstance(value, list) else []
            for i, item in enumerate(items):
                _flatten(child, item, f"{path}[{i}]", out)
        else:
            _flatten(child, value, path, out)


def _regex_candidates(
    f: FieldSpec, text: str, registry: Registry, index: TextIndex
) -> list[Candidate]:
    out = []
    for m in f.methods:
        if m.regex is None:
            continue
        pattern = re.compile(expand_macros(m.regex.pattern, registry.macros), re.MULTILINE)
        hits = list(pattern.finditer(text))
        if m.regex.reject_line:
            reject = re.compile(m.regex.reject_line)
            hits = [h for h in hits if not reject.search(_line(text, h.start()))]
        if m.regex.occurrence == "first":
            hits = hits[:1]
        elif m.regex.occurrence == "last":
            hits = hits[-1:]
        for h in hits:
            c = _candidate(f, h.group(m.regex.group), "regex", index)
            out.append(_with_span(c, h.span(m.regex.group)))
    return out


def _line(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start : end if end >= 0 else len(text)]


def _with_span(c: Candidate, span: tuple[int, int]) -> Candidate:
    return Candidate(**{**c.__dict__, "span": span})


def extract(
    doc: Document, dt: DocType, cfg: AppConfig, clients: Clients, registry: Registry
) -> dict[str, list[Candidate]]:
    """Kandydaci dla konkretnych ścieżek pól. Pola list mają indeksy, np. ``a[0].b``."""
    text = document_text(doc, dt, cfg.llm.max_text_chars)
    has_ocr = any(p.source == "ocr" for p in doc.pages)
    index = TextIndex(text, fuzzy=cfg.ocr.grounding_similarity if has_ocr else None)
    candidates: dict[str, list[Candidate]] = {}

    for f in dt.fields:
        if "[]" not in f.path:
            found = _regex_candidates(f, text, registry, index)
            if found:
                candidates.setdefault(f.path, []).extend(found)

    schema = llm_schema(dt, registry)
    if schema is not None and clients.llm is not None:
        user = f'Rodzaj dokumentu: {dt.label}\n\nTekst dokumentu:\n"""\n{text}\n"""'
        try:
            resp = clients.llm.complete_json(
                SYSTEM_PROMPT + field_guide(dt, registry), user, schema
            )
        except LLMUnavailable as exc:
            log.warning("LLM niedostępny (%s): %s", doc.rel_path, exc)
        else:
            flat: dict[str, tuple[FieldSpec, Any]] = {}
            _flatten(build_tree(dt.fields), resp.data, "", flat)
            for path, (f, raw) in flat.items():
                instance = path.rsplit(".", 1)[0] if "[" in path else None
                candidates.setdefault(path, []).append(_candidate(f, raw, "llm", index, instance))

    for f in dt.fields:
        if "[]" not in f.path:
            for c in _choice_candidates(f, text, registry, clients, index):
                candidates.setdefault(f.path, []).append(c)

    _derive(dt, registry, candidates, index)
    return candidates


CHOICE_CONTEXT_CHARS = 3000


def _choice_options(f: FieldSpec, registry: Registry) -> list[Option]:
    if f.dictionary:
        entries = registry.dictionaries[f.dictionary].spec.entries
        return [Option(str(e.key), e.value, e.description or "") for e in entries]
    return [Option(str(k), str(v)) for k, v in (f.options or {}).items()]


def _context_text(ctx: ChoiceContext, text: str, registry: Registry) -> str | None:
    """Wszystkie trafienia regexu wycinka (bez powtórzeń) albo ``None``, gdy nic nie pasuje."""
    if ctx.regex is None:
        return None  # segmenty dla choice: jeszcze nie (WP4), więc następny wycinek
    pattern = re.compile(expand_macros(ctx.regex, registry.macros), re.MULTILINE)
    parts = [h.group(0).strip() for h in pattern.finditer(text)]
    return "\n…\n".join(dict.fromkeys(parts)) if parts else None


def _choice_candidates(
    f: FieldSpec, text: str, registry: Registry, clients: Clients, index: TextIndex
) -> list[Candidate]:
    """Metoda ``choice``: model decyzyjny wybiera opcję (słownik albo ``options``) na wycinku.

    Wycinek to pierwszy z ``context``, który występuje w tekście (bez żadnego: cały tekst).
    ``override`` to drugi wycinek: jego decyzja zastępuje główną tylko wtedy, gdy wskaże jedną
    z ``override.options`` (np. zaniechanie, którego nie opisuje zdanie o czynności).
    """
    out = []
    for m in f.methods:
        if m.choice is None:
            continue
        ch = m.choice
        context = next(
            (c for ctx in ch.contexts if (c := _context_text(ctx, text, registry))), text
        )
        options = _choice_options(f, registry)
        if ch.allow_none:
            options.append(Option(NONE_OPTION_ID, "Żadna z powyższych / brak informacji"))
        try:
            scores = clients.decision.choose(context[:CHOICE_CONTEXT_CHARS], ch.question, options)
        except DecisionUnavailable as exc:
            log.warning("model decyzyjny niedostępny dla %s: %s", f.path, exc)
            continue
        best = max(scores, key=lambda k: scores[k])
        notes: tuple[str, ...] = ()
        if ch.override is not None:
            alt = _override_choice(ch, text, registry, clients, options, f.path)
            if alt is not None:
                scores, best = alt, max(alt, key=lambda k: alt[k])
                notes = (f"z wycinka override: {best}",)
        if best == NONE_OPTION_ID or scores[best] < ch.min_confidence:
            continue
        raw: Any = int(best) if f.type == "int" else best
        c = _candidate(f, raw, "choice", index)
        out.append(
            Candidate(**{**c.__dict__, "confidence": scores[best], "notes": c.notes + notes})
        )
    return out


def _override_choice(
    ch: ChoiceMethod,
    text: str,
    registry: Registry,
    clients: Clients,
    options: list[Option],
    path: str,
) -> dict[str, float] | None:
    """Rozkład z wycinka ``override``, gdy jego najlepsza opcja należy do ``override.options``
    i ma co najmniej ``override.min_confidence``."""
    ov = ch.override
    assert ov is not None
    context = _context_text(ov.context, text, registry)
    if context is None:
        return None
    try:
        scores = clients.decision.choose(context[:CHOICE_CONTEXT_CHARS], ch.question, options)
    except DecisionUnavailable as exc:
        log.warning("model decyzyjny niedostępny dla %s (override): %s", path, exc)
        return None
    best = max(scores, key=lambda k: scores[k])
    if best not in {str(o) for o in ov.options} or scores[best] < ov.min_confidence:
        return None
    return scores


def _best(cands: list[Candidate]) -> Candidate | None:
    return next((c for c in cands if c.valid and c.value is not None), None)


def _derive(
    dt: DocType, registry: Registry, candidates: dict[str, list[Candidate]], index: TextIndex
) -> None:
    """Pola ``derived``: wartość z innego pola tej samej instancji listy (albo z góry)."""
    for f in dt.fields:
        for m in f.methods:
            if m.derived is None:
                continue
            d = m.derived
            for path in _concrete_paths(f.path, candidates):
                source = _source_path(path, f.path, d.source) if d.source else None
                src = _best(candidates.get(source, [])) if source else None
                if d.kind == "lookup":
                    raw = registry.dictionaries[d.lookup].value(src.value) if src else None
                elif d.kind == "presence":
                    raw = d.presence.present if src else d.presence.absent
                else:
                    raw = d.const
                candidates.setdefault(path, []).append(_candidate(f, raw, "derived", index))


def _concrete_paths(pattern: str, candidates: dict[str, list[Candidate]]) -> list[str]:
    """Konkretne ścieżki dla pola wzorcowego na podstawie instancji list już znalezionych."""
    if "[]" not in pattern:
        return [pattern]
    head = pattern[: pattern.rindex("[]")]
    rx = re.compile(re.escape(head) + r"\[(\d+)\]")
    indexes = sorted({int(m.group(1)) for p in candidates if (m := rx.match(p))})
    tail = pattern[pattern.rindex("[]") + 2 :]
    return [f"{head}[{i}]{tail}" for i in (indexes or [0])]


def _source_path(concrete: str, pattern: str, source: str) -> str:
    """Ścieżka źródła z tymi samymi indeksami list co pole docelowe."""
    out = source
    for m in re.finditer(r"([^.\[\]]+)\[(\d+)\]", concrete):
        out = out.replace(f"{m.group(1)}[]", f"{m.group(1)}[{m.group(2)}]", 1)
    return out
