"""Krok 3 pipeline'u: kandydaci wartości dla każdego pola (README 5, 6). Własność: WP3.

Metody z configu: ``regex`` (w całym tekście albo w segmencie pola; pola list tylko
w elementach segmentu listy, ``segments.py``), ``llm`` (jedno zapytanie na dokument, schemat
JSON z pól; pole bez metod też idzie do LLM) i ``derived`` (słownik, stała, obecność innego
pola). Każdy kandydat jest od razu znormalizowany i sprawdzony: format, to, czy wartość
występuje w tekście (Z2), a przy numerach identyfikacyjnych także etykieta przy wartości.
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
from ..normalize.grounding import (
    TextIndex,
    account_as_written,
    complete_account,
    grounded,
    labelled,
)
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
from .segments import Span, find_segments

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
    if f.type == "account_number" and value is None and (full := complete_account(index, raw)):
        value = full  # LLM obciął rachunek z tabeli (skany UZP 0001, 0006): jedyny pełny w tekście
        notes.append(f"rachunek uzupełniony z tekstu: {raw!r}")
    if f.type == "account_number" and value is not None:
        value = account_as_written(index, value)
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
    if valid and method != "derived" and not labelled(index, f.type, value):
        valid = False
        notes.append(f"brak etykiety {f.type.upper()} przy wartości w tekście")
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
    f: FieldSpec,
    text: str,
    registry: Registry,
    index: TextIndex,
    windows: list[Span] | None = None,
    element: int | None = None,
    full: tuple[str, TextIndex] | None = None,
) -> list[Candidate]:
    """Kandydaci z metod ``regex``; ``windows`` zawęża szukanie do zakresów (segment).

    Metoda z ``whole_text`` szuka w całym tekście; w polu listy tylko dla elementu 0.
    """
    out = []
    for m in f.methods:
        if m.regex is None:
            continue
        pattern = re.compile(expand_macros(m.regex.pattern, registry.macros), re.MULTILINE)
        if m.regex.all_pages:  # cały dokument: własny tekst i indeks, bez offsetów w śladzie
            if full is None:
                continue
            for h in pattern.finditer(full[0]):
                out.append(_candidate(f, h.group(m.regex.group), "regex", full[1]))
                if m.regex.occurrence != "all":
                    break
            continue
        if m.regex.whole_text:
            ranges = [(0, len(text))] if element in (None, 0) else []
        else:
            ranges = windows if windows is not None else [(0, len(text))]
        hits = [h for s, e in ranges for h in pattern.finditer(text, s, e)]
        if m.regex.reject_line:
            reject = re.compile(m.regex.reject_line)
            hits = [h for h in hits if not reject.search(_line(text, h.start()))]
        if m.regex.occurrence == "first":
            hits = hits[:1]
        elif m.regex.occurrence == "last":
            hits = hits[-1:]
        for h in hits:
            if m.regex.value is not None:  # flaga: trafienie wzorca daje stałą wartość
                out.append(_with_span(_candidate(f, m.regex.value, "regex", index), h.span()))
                continue
            c = _candidate(f, h.group(m.regex.group), "regex", index)
            out.append(_with_span(c, h.span(m.regex.group)))
    return out


def _list_elements(f: FieldSpec, dt: DocType, spans: dict[str, list[Span]]) -> list[Span] | None:
    """Zakresy elementów listy dla pola listy z regexem: segment pola albo segment listy.

    ``None``, gdy pole nie ma regexu, leży w liście zagnieżdżonej albo lista nie ma segmentu
    (wtedy pole wyciąga tylko LLM, jak dotąd).
    """
    if f.path.count("[]") != 1 or not any(m.regex is not None for m in f.methods):
        return None
    prefix = f.path.split("[]", 1)[0] + "[]"
    list_spec = dt.spec.lists.get(prefix)
    sid = f.segment or (list_spec.segment if list_spec else None)
    if sid is None:
        return None
    return spans.get(sid, [])


def _align_to_segments(
    flat: dict[str, tuple[FieldSpec, Any]],
    dt: DocType,
    spans: dict[str, list[Span]],
    text: str,
) -> dict[str, tuple[FieldSpec, Any]]:
    """Numeruje elementy list z LLM tak jak elementy segmentu listy (kolejność w tekście).

    LLM potrafi podać zamawiających w innej kolejności niż dokument, a kandydaci z regexu mają
    indeks elementu segmentu. Bez tego nazwa jednego zamawiającego trafia do rekordu z NIP-em
    drugiego. Element LLM przypisujemy do elementu segmentu, w którego tekście występuje
    najwięcej jego wartości. Numerację zmieniamy tylko przy jednoznacznym, różnowartościowym
    przypisaniu wszystkich elementów. Element bez wartości odpada; element, którego nie da się
    przypisać (same krótkie wartości), blokuje zmianę numeracji, żeby niczego nie skleić.
    """
    out = dict(flat)
    for prefix, ls in dt.spec.lists.items():
        if prefix.count("[]") != 1 or ls.segment is None or len(spans.get(ls.segment, [])) < 2:
            continue
        base = prefix[:-2]
        rx = re.compile(re.escape(base) + r"\[(\d+)\]\.(.+)")
        items: dict[int, list[str]] = {}
        present: set[int] = set()  # elementy z jakąkolwiek wartością
        for path, (_, raw) in out.items():
            if not (m := rx.fullmatch(path)) or raw is None or not str(raw).strip():
                continue
            present.add(int(m.group(1)))
            if len(str(raw).strip()) >= 4:
                items.setdefault(int(m.group(1)), []).append(_fold_text(str(raw)))
        if present - set(items):
            continue
        windows = [_fold_text(text[s:e]) for s, e in spans[ls.segment]]
        mapping = _assign(items, windows)
        if mapping is None or all(i == j for i, j in mapping.items()):
            continue
        moved = {}
        for path in list(out):
            if m := rx.fullmatch(path):
                value = out.pop(path)
                if int(m.group(1)) in mapping:  # elementy bez wartości odpadają
                    moved[f"{base}[{mapping[int(m.group(1))]}].{m.group(2)}"] = value
        out.update(moved)
    return out


def _assign(items: dict[int, list[str]], windows: list[str]) -> dict[int, int] | None:
    """Element LLM → element segmentu z największą liczbą jego wartości; ``None``, gdy niejasne."""
    mapping: dict[int, int] = {}
    for i, values in items.items():
        scores = [sum(_occurs(v, w) for v in values) for w in windows]
        best = max(range(len(windows)), key=lambda j: scores[j])
        if scores[best] == 0 or scores.count(scores[best]) > 1:
            return None
        mapping[i] = best
    return mapping if len(set(mapping.values())) == len(mapping) else None


_NUMBER = re.compile(r"\d[\d \-./]*\d")


def _occurs(value: str, window: str) -> bool:
    """Wartość w tekście elementu: numer jako jedna z liczb okna, tekst jako całe słowa."""
    d = re.sub(r"\D", "", value)
    if len(d) >= 9:
        return any(re.sub(r"\D", "", n) == d for n in _NUMBER.findall(window))
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", window) is not None


def _fold_text(value: str) -> str:
    return " ".join(value.split()).lower()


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
    spans = find_segments(dt.spec.segments, text, registry.macros)

    full = None
    if any(m.regex and m.regex.all_pages for f in dt.fields for m in f.methods):
        whole = "\n\n".join(p.text.strip() for p in doc.pages if p.text.strip())
        full = (whole, TextIndex(whole, fuzzy=index.fuzzy))
    for f in dt.fields:
        if "[]" not in f.path:
            windows = spans.get(f.segment, []) if f.segment else None
            found = _regex_candidates(f, text, registry, index, windows, full=full)
            if found:
                candidates.setdefault(f.path, []).extend(found)
            continue
        elements = _list_elements(f, dt, spans) or []
        n = len(elements)
        if (
            not n
            and f.path.count("[]") == 1
            and any(m.regex and m.regex.whole_text for m in f.methods)
        ):
            n = 1  # brak segmentu, ale metoda z całego tekstu może dać wartość elementu 0
        for i in range(n):
            path = f.path.replace("[]", f"[{i}]", 1)
            instance = path.rsplit(".", 1)[0]
            windows = [elements[i]] if i < len(elements) else []
            for c in _regex_candidates(f, text, registry, index, windows, element=i):
                candidates.setdefault(path, []).append(
                    Candidate(**{**c.__dict__, "instance": instance})
                )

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
            flat = _align_to_segments(flat, dt, spans, text)
            for path, (f, raw) in flat.items():
                instance = path.rsplit(".", 1)[0] if "[" in path else None
                candidates.setdefault(path, []).append(_candidate(f, raw, "llm", index, instance))

    for f in dt.fields:
        if "[]" not in f.path:
            for c in _choice_candidates(f, text, registry, clients, index, spans):
                candidates.setdefault(f.path, []).append(c)

    _drop_foreign(candidates, dt, spans, text)
    _derive(dt, registry, candidates, index)
    return candidates


_PARTY_ID_TYPES = frozenset({"nip", "regon", "krs"})
_DIGIT_SEP = r"[\s\-./]{0,4}"


def _drop_foreign(
    candidates: dict[str, list[Candidate]],
    dt: DocType,
    spans: dict[str, list[Span]],
    text: str,
) -> None:
    """Odrzuca NIP/REGON/KRS elementu listy, gdy numer stoi w tekście tylko w segmentach innej strony.

    LLM wpisywał Odwołującemu NIP Zamawiającego (Budimex: „Zamawiający: … NIP: 973-05-88-281”),
    a regex z luźnym oknem łapał KRS kancelarii. Numer, którego nie ma nigdzie poza blokiem innej
    strony (``lists.<lista>.foreign_segments``), do elementu tej listy nie należy. Numer spoza
    bloków (papier firmowy, okładka) zostaje: fbserwis ma NIP Odwołującego tylko w nagłówku.
    """
    by_path = {f.path: f for f in dt.fields}
    for prefix, ls in dt.spec.lists.items():
        foreign = [sp for sid in ls.foreign_segments for sp in spans.get(sid, [])]
        # tylko gdy jest też własny blok: bez jego etykiety (OCR zgubił „Zamawiający:”, skan UZP 0009)
        # blok drugiej strony rozlewa się na ten element i obejmuje jego numery
        if not foreign or not spans.get(ls.segment or ""):
            continue
        own = re.compile(re.escape(prefix[:-2]) + r"\[\d+\]\.")
        for path, cands in candidates.items():
            f = by_path.get(re.sub(r"\[\d+\]", "[]", path))
            if f is None or f.type not in _PARTY_ID_TYPES or not own.match(path):
                continue
            for k, c in enumerate(cands):
                d = re.sub(r"\D", "", str(c.value)) if c.valid and c.value is not None else ""
                if not d:
                    continue
                number = re.compile(r"(?<!\d)" + _DIGIT_SEP.join(d) + r"(?!\d)")
                hits = [m.start() for m in number.finditer(text)]
                if hits and all(any(s <= h < e for s, e in foreign) for h in hits):
                    note = f"{f.type.upper()} stoi tylko w bloku innej strony"
                    cands[k] = Candidate(
                        **{**c.__dict__, "valid": False, "notes": (*c.notes, note)}
                    )


CHOICE_CONTEXT_CHARS = 3000


def _choice_options(f: FieldSpec, registry: Registry) -> list[Option]:
    if f.dictionary:
        entries = registry.dictionaries[f.dictionary].spec.entries
        return [Option(str(e.key), e.value, e.description or "") for e in entries]
    return [Option(str(k), str(v)) for k, v in (f.options or {}).items()]


def _context_text(
    ctx: ChoiceContext,
    text: str,
    registry: Registry,
    spans: dict[str, list[Span]] | None = None,
) -> str | None:
    """Trafienia regexu wycinka (bez powtórzeń) albo tekst segmentu; ``None``, gdy nic nie ma."""
    if ctx.regex is None:
        parts = [text[s:e].strip() for s, e in (spans or {}).get(ctx.segment or "", [])]
        return "\n…\n".join(p for p in parts if p) or None
    pattern = re.compile(expand_macros(ctx.regex, registry.macros), re.MULTILINE)
    parts = [h.group(0).strip() for h in pattern.finditer(text)]
    return "\n…\n".join(dict.fromkeys(parts)) if parts else None


def _choice_candidates(
    f: FieldSpec,
    text: str,
    registry: Registry,
    clients: Clients,
    index: TextIndex,
    spans: dict[str, list[Span]] | None = None,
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
            (c for ctx in ch.contexts if (c := _context_text(ctx, text, registry, spans))), text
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
            alt = _override_choice(ch, text, registry, clients, options, f.path, spans)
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
    spans: dict[str, list[Span]] | None = None,
) -> dict[str, float] | None:
    """Rozkład z wycinka ``override``, gdy jego najlepsza opcja należy do ``override.options``
    i ma co najmniej ``override.min_confidence``."""
    ov = ch.override
    assert ov is not None
    context = _context_text(ov.context, text, registry, spans)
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
