"""Warstwa tekstowa, obrazy na stronie i render PDF-a (README 5.2). Własność: WP1.

pdfium nie jest bezpieczne wątkowo, więc ten moduł wołamy tylko z jednego wątku.
Równolegle idą wyłącznie zapytania do endpointu OCR.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image


@dataclass(frozen=True)
class PageInfo:
    index: int
    text: str  # warstwa tekstowa po normalizacji końców linii i NFC
    chars: int  # znaki niebiałe
    image_coverage: float  # udział powierzchni strony pod obrazami, [0, 1]
    has_objects: bool  # strona nie jest pusta (tekst, obrazy, ścieżki)


_SPACED = re.compile(r"(?<![\w])(?:[A-ZĄĆĘŁŃÓŚŹŻ] ){3,}[A-ZĄĆĘŁŃÓŚŹŻ](?![\w])")


def join_spaced_capitals(text: str) -> str:
    """„P E Ł N O M O C N I C T W O” → „PEŁNOMOCNICTWO” (rozstrzelone nagłówki)."""
    return _SPACED.sub(lambda m: m.group(0).replace(" ", ""), text)


# Warstwa tekstowa części PDF-ów wstawia spację po „ó” w środku słowa („Rzeszó w”, „głó wny”). Żadne polskie
# słowo nie kończy się na „ó” przed słowem z małej litery; w dane/ i syntetycznych 0 trafień.
_SPLIT_O = re.compile(r"(?<=[^\W\d_])ó (?=[a-ząćęłńśźż])")


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufffe", "")
    text = _SPLIT_O.sub("ó", unicodedata.normalize("NFC", text))
    return join_spaced_capitals(text)


def image_coverage(page: pdfium.PdfPage) -> float:
    """Suma pól obrazów przyciętych do strony, ograniczona do 1.

    Nakładające się obrazy liczą się podwójnie, co tylko przybliża stronę do progu
    skanu. Skany mają jeden obraz na całą stronę, więc to wystarcza.
    """
    w, h = page.get_size()
    area = w * h
    if area <= 0:
        return 0.0
    covered = 0.0
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = obj.get_bounds()
        left, bottom, right, top = max(left, 0), max(bottom, 0), min(right, w), min(top, h)
        if right > left and top > bottom:
            covered += (right - left) * (top - bottom)
    return min(covered / area, 1.0)


def analyze(pdf: pdfium.PdfDocument) -> list[PageInfo]:
    infos = []
    for i in range(len(pdf)):
        page = pdf[i]
        textpage = page.get_textpage()
        text = normalize_text(textpage.get_text_range())
        infos.append(
            PageInfo(
                index=i,
                text=text,
                chars=sum(1 for c in text if not c.isspace()),
                image_coverage=image_coverage(page),
                has_objects=next(iter(page.get_objects(max_depth=0)), None) is not None,
            )
        )
    return infos


def render(pdf: pdfium.PdfDocument, index: int, dpi: int) -> Image.Image:
    """Render strony w zadanym DPI, z uwzględnieniem /Rotate strony, w RGB."""
    page = pdf[index]
    bitmap = page.render(scale=dpi / 72, may_draw_forms=True)
    return bitmap.to_pil().convert("RGB")
