"""Rozpoznanie formatu pliku po zawartości, nie po rozszerzeniu (README 4.1). Własność: WP1."""

from __future__ import annotations

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
TIFF = "image/tiff"
UNKNOWN = "application/octet-stream"

IMAGE_TYPES = frozenset({PNG, JPEG, TIFF})

_PDF_HEADER_WINDOW = 1024  # część PDF-ów ma śmieci przed nagłówkiem, czytniki to tolerują


def detect(data: bytes) -> str:
    """MIME z magic bytes: PDF, PNG, JPEG, TIFF albo ``UNKNOWN``."""
    if b"%PDF-" in data[:_PDF_HEADER_WINDOW]:
        return PDF
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return TIFF
    return UNKNOWN
