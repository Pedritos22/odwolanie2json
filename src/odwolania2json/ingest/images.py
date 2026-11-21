"""Obrazy stron dla OCR: klatki, orientacja, skala, PNG (README 5.2). Własność: WP1."""

from __future__ import annotations

import io

from PIL import Image, ImageOps, ImageSequence

Image.MAX_IMAGE_PIXELS = 200_000_000  # skany A3 w 600 DPI, a wciąż ochrona przed bombą


def frames(data: bytes) -> list[Image.Image]:
    """Wszystkie klatki obrazu (TIFF bywa wielostronicowy), obrócone według EXIF, w RGB."""
    with Image.open(io.BytesIO(data)) as img:
        out = []
        for frame in ImageSequence.Iterator(img):
            out.append(to_rgb(ImageOps.exif_transpose(frame.copy())))
        return out


def to_rgb(img: Image.Image) -> Image.Image:
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA", "P") or "transparency" in img.info:
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def fit(img: Image.Image, max_side: int) -> Image.Image:
    """Skaluje tak, by dłuższy bok miał ``max_side`` px (w górę też: małe zdjęcia czyta się lepiej)."""
    w, h = img.size
    longest = max(w, h)
    if longest == max_side:
        return img
    scale = max_side / longest
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return img.resize(size, Image.Resampling.LANCZOS)


def rotate(img: Image.Image, degrees: int) -> Image.Image:
    """Obrót o wielokrotność 90° przeciwnie do ruchu wskazówek zegara."""
    if degrees % 360 == 0:
        return img
    return img.rotate(degrees, expand=True)


def split_halves(img: Image.Image, overlap: float = 0.05) -> tuple[Image.Image, Image.Image]:
    """Górna i dolna połowa strony z zakładką, żeby żaden wiersz nie zginął na cięciu."""
    w, h = img.size
    pad = round(h * overlap / 2)
    mid = h // 2
    return img.crop((0, 0, w, min(h, mid + pad))), img.crop((0, max(0, mid - pad), w, h))


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()
