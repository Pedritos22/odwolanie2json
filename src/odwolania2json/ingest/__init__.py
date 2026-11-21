"""Krok 1 pipeline'u: plik → ``Document`` z tekstem per strona (README 5, 5.2). Własność: WP1.

Strony z warstwą tekstową czytamy z PDF-a. Strony będące skanem i pliki graficzne
idą do OCR przez ``OCRClient`` (endpoint w UE, ADR-2). Bez OCR albo przy awarii
endpointu przebieg trwa dalej, a dokument dostaje flagi opisujące, czego brakuje.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from ..models import Document, OCRClient, OCRUnavailable, Page
from ..registry import AppConfig, OcrConfig
from . import formats, images, pdf
from .ocr_page import PageOCR, ocr_image
from .quality import text_quality

log = logging.getLogger(__name__)

FLAG_OCR = "OCR"
FLAG_EMPTY = "PUSTY_TEKST"
FLAG_UNKNOWN_FORMAT = "NIEZNANY_FORMAT"
FLAG_OCR_DISABLED = "OCR_WYLACZONY"
FLAG_OCR_UNAVAILABLE = "OCR_NIEDOSTEPNY"

__all__ = ["load", "needs_ocr", "unreadable_message"]


def correct_ocr(text: str, cfg: OcrConfig) -> str:
    """Poprawki typowych błędów OCR z configu (np. „Sp. Z 0.0.” → „Sp. z o.o.”)."""
    for c in cfg.corrections:
        text = re.sub(c.pattern, c.replacement, text)
    return pdf.join_spaced_capitals(text)


def needs_ocr(info: pdf.PageInfo, cfg: OcrConfig) -> bool:
    """Czy strona PDF-a jest skanem (README 5.2)."""
    if info.chars == 0:
        return info.has_objects
    if info.image_coverage < cfg.scan_image_coverage:
        return False
    if cfg.scanned_page_policy == "reocr":
        return True
    return (
        info.chars < cfg.min_chars_per_page
        or text_quality(info.text, cfg.quality.common_words) < cfg.min_quality
    )


def load(path: Path, input_root: Path, cfg: AppConfig, ocr: OCRClient | None = None) -> Document:
    """Czyta plik. Wyjątki (np. uszkodzony PDF) obsługuje pipeline jako status ``error``."""
    data = path.read_bytes()
    mime = formats.detect(data)
    doc_flags: set[str] = set()

    text_pages: dict[int, pdf.PageInfo] = {}
    to_ocr: dict[int, Image.Image] = {}
    if mime == formats.PDF:
        document = pdfium.PdfDocument(data)
        try:
            for info in pdf.analyze(document):
                text_pages[info.index] = info
                if needs_ocr(info, cfg.ocr):
                    to_ocr[info.index] = images.fit(
                        pdf.render(document, info.index, cfg.ocr.dpi), cfg.ocr.max_side_px
                    )
        finally:
            document.close()
    elif mime in formats.IMAGE_TYPES:
        for i, frame in enumerate(images.frames(data)):
            to_ocr[i] = images.fit(frame, cfg.ocr.max_side_px)
    else:
        doc_flags.add(FLAG_UNKNOWN_FORMAT)

    results, failure_flag = _run_ocr(to_ocr, ocr, cfg.ocr, path.name)
    pages = []
    for index in sorted(text_pages.keys() | to_ocr.keys()):
        info = text_pages.get(index)
        layer_text = info.text if info else ""
        result = results.get(index)
        if result is not None:
            text = correct_ocr(result.text, cfg.ocr)
            page = Page(index, text, "ocr", result.confidence, result.flags)
        elif index in to_ocr:
            # OCR był potrzebny, ale go nie ma: zostaje to, co daje warstwa tekstowa
            page = Page(index, layer_text, "text_layer", None, frozenset({failure_flag}))
        else:
            page = Page(index, layer_text, "text_layer", None)
        pages.append(page)
        doc_flags |= page.flags

    if any(p.source == "ocr" for p in pages):
        doc_flags.add(FLAG_OCR)
    if not any(p.text.strip() for p in pages):
        doc_flags.add(FLAG_EMPTY)
    return Document(
        path=path.resolve(),
        rel_path=path.relative_to(input_root),
        sha256=hashlib.sha256(data).hexdigest(),
        mime=mime,
        pages=pages,
        flags=frozenset(doc_flags),
    )


def _run_ocr(
    to_ocr: dict[int, Image.Image], client: OCRClient | None, cfg: OcrConfig, label: str
) -> tuple[dict[int, PageOCR], str]:
    """OCR stron równolegle. Po pierwszej awarii endpointu reszta stron nie czeka na ponowienia."""
    if not to_ocr:
        return {}, FLAG_OCR_UNAVAILABLE
    if client is None:
        return {}, FLAG_OCR_DISABLED

    broken = threading.Event()

    def work(index: int) -> PageOCR | None:
        if broken.is_set():
            return None
        try:
            return ocr_image(to_ocr[index], client, cfg)
        except OCRUnavailable as exc:
            if not broken.is_set():
                log.warning("OCR niedostępny (%s, strona %d): %s", label, index + 1, exc)
            broken.set()
            return None

    with ThreadPoolExecutor(max_workers=min(cfg.concurrency, len(to_ocr))) as pool:
        done = dict(zip(to_ocr, pool.map(work, to_ocr), strict=True))
    return {i: r for i, r in done.items() if r is not None}, FLAG_OCR_UNAVAILABLE


def unreadable_message(doc: Document) -> str | None:
    """Komunikat dla statusu ``error``, gdy dokument nie ma żadnego tekstu (README 4.3, 5.2)."""
    if FLAG_EMPTY not in doc.flags or FLAG_UNKNOWN_FORMAT in doc.flags:
        return None
    if FLAG_OCR_DISABLED in doc.flags:
        return "plik bez warstwy tekstowej, a OCR jest wyłączony (config/app.yaml: ocr.enabled)"
    if FLAG_OCR_UNAVAILABLE in doc.flags:
        return "plik bez warstwy tekstowej, a endpoint OCR jest niedostępny (szczegóły w logu)"
    if FLAG_OCR in doc.flags:
        return "OCR nie odczytał tekstu z żadnej strony"
    return "plik nie zawiera tekstu"
