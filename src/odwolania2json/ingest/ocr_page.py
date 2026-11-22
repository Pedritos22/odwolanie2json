"""OCR jednej strony z obsługą pętli i orientacji (README 5.2). Własność: WP1.

Klient OCR rozpoznaje jeden obraz. Tu decydujemy, co zrobić z wynikiem: pociąć stronę
na połówki przy pętli modelu, spróbować obrotów przy złej jakości i ustawić flagi.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

from ..models import OCRClient, OCRResult, OCRUnavailable
from ..registry import OcrConfig
from . import images
from .quality import LOOP_REPETITION, repeated_tail, repetition_ratio, text_quality

FLAG_LOOP = "OCR_PETLA"
FLAG_HALVES = "OCR_POLOWKI"
FLAG_LOW_CONFIDENCE = "OCR_NISKA_PEWNOSC"
FLAG_ROTATION = "OCR_OBROT_{}"

ROTATIONS = (180, 90, 270)  # 180° najczęściej: kartka włożona do skanera odwrotnie


@dataclass(frozen=True)
class PageOCR:
    text: str
    confidence: float | None
    flags: frozenset[str]
    quality: float
    calls: int  # wywołania endpointu (bez trafień w cache) do śladu i kosztów


@dataclass
class _Attempt:
    text: str
    confidence: float | None
    looped: bool
    split: bool
    calls: int


def _is_loop(res: OCRResult) -> bool:
    return (
        res.finish_reason == "length"
        or repeated_tail(res.text) is not None
        or repetition_ratio(res.text) > LOOP_REPETITION
    )


def _trim(text: str) -> str:
    cut = repeated_tail(text)
    return text[:cut].rstrip() if cut is not None else text


def _merge_halves(top: str, bottom: str, max_overlap_lines: int = 6) -> str:
    """Skleja tekst połówek i usuwa wiersze zdublowane przez zakładkę."""
    top_lines = top.rstrip().splitlines()
    bottom_lines = bottom.lstrip().splitlines()
    for n in range(min(max_overlap_lines, len(top_lines), len(bottom_lines)), 0, -1):
        tail = [x.strip() for x in top_lines[-n:]]
        head = [x.strip() for x in bottom_lines[:n]]
        if tail == head:
            bottom_lines = bottom_lines[n:]
            break
    return "\n".join(top_lines + bottom_lines)


def _mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def _recognize(img: Image.Image, client: OCRClient) -> tuple[OCRResult, int]:
    res = client.recognize(images.to_png(img))
    return res, 0 if res.cached else 1


def _attempt(img: Image.Image, client: OCRClient, cfg: OcrConfig) -> _Attempt:
    res, calls = _recognize(img, client)
    if not _is_loop(res):
        return _Attempt(res.text, res.confidence, False, False, calls)
    fallback = _Attempt(_trim(res.text), res.confidence, True, False, calls)
    if not cfg.split_on_loop:
        return fallback
    parts = []
    try:
        for half in images.split_halves(img):
            r, c = _recognize(half, client)
            calls += c
            parts.append(r)
    except OCRUnavailable:
        fallback.calls = calls
        return fallback  # endpoint padł w trakcie: zostaje obcięty tekst całej strony
    looped = any(_is_loop(r) for r in parts)
    text = _merge_halves(*(_trim(r.text) for r in parts))
    return _Attempt(text, _mean([r.confidence for r in parts]), looped, True, calls)


def _good(quality: float, confidence: float | None, cfg: OcrConfig) -> bool:
    """Strona nie wymaga prób obrotu: tekst ma sens i (jeśli znamy) pewność OCR nie jest niska.

    Sama „jakość” tekstu nie wystarcza: odwrócona strona daje śmieci, które ją przechodzą
    (scan-sim: jakość 0.50–0.64 przy pewności 0.24–0.34).
    """
    low_conf = confidence is not None and confidence < cfg.rotation_confidence
    return quality >= cfg.min_quality and not low_conf


def _better(quality: float, conf: float | None, best_q: float, best_conf: float | None) -> bool:
    """Lepsza próba: wyraźnie inna pewność OCR decyduje, a przy podobnej pewności jakość tekstu."""
    if conf is not None and best_conf is not None and abs(conf - best_conf) > 0.05:
        return conf > best_conf
    return quality > best_q


def ocr_image(img: Image.Image, client: OCRClient, cfg: OcrConfig) -> PageOCR:
    """OCR strony.

    ``OCRUnavailable`` przy pierwszym wywołaniu przechodzi dalej (decyduje ``ingest.load``).
    Awaria przy dodatkowych próbach (połówki, obroty) zostawia najlepszy wynik do tej pory.
    """
    words = cfg.quality.common_words
    flags: set[str] = set()
    first = _attempt(img, client, cfg)
    calls = first.calls
    best = (text_quality(first.text, words), 0, first)

    if cfg.try_rotations and not _good(best[0], first.confidence, cfg):
        for degrees in ROTATIONS:
            try:
                attempt = _attempt(images.rotate(img, degrees), client, cfg)
            except OCRUnavailable:
                break
            calls += attempt.calls
            quality = text_quality(attempt.text, words)
            if _better(quality, attempt.confidence, best[0], best[2].confidence):
                best = (quality, degrees, attempt)
            if _good(best[0], best[2].confidence, cfg):
                break

    quality, degrees, chosen = best
    if degrees:
        flags.add(FLAG_ROTATION.format(degrees))
    if chosen.looped:
        flags.add(FLAG_LOOP)
    if chosen.split:
        flags.add(FLAG_HALVES)
    if chosen.confidence is not None and chosen.confidence < cfg.low_confidence:
        flags.add(FLAG_LOW_CONFIDENCE)
    return PageOCR(chosen.text, chosen.confidence, frozenset(flags), quality, calls)
