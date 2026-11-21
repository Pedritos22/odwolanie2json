"""Małe PDF-y i obrazy do testów ingestu, generowane w locie (bez danych organizatora)."""

from __future__ import annotations

import io

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

A4_PX = (1240, 1754)  # A4 w 150 DPI


def text_pdf(pages: list[str]) -> bytes:
    """PDF z warstwą tekstową (Helvetica, tekst ASCII, jedna linia na wiersz)."""
    objects: list[bytes] = []
    n = len(pages)
    page_ids = [4 + 2 * i for i in range(n)]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode()
    objects.append(b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(n).encode() + b" >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        lines = []
        for j, line in enumerate(text.splitlines()):
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            lines.append(f"BT /F1 11 Tf 50 {780 - 14 * j} Td ({safe}) Tj ET")
        stream = "\n".join(lines).encode("latin-1")
        content_id = page_ids[i] + 1
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents "
            + str(content_id).encode()
            + b" 0 R >>"
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{num} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def page_image(marker: bool = True, size: tuple[int, int] = A4_PX) -> Image.Image:
    """Biała strona z kilkoma „wierszami”. Czarny kwadrat w lewym górnym rogu wyznacza orientację."""
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    for k in range(12):
        y = 200 + 90 * k
        draw.rectangle((120, y, size[0] - 120, y + 20), fill=(60, 60, 60))
    if marker:
        draw.rectangle((0, 0, 80, 80), fill="black")
    return img


def is_upright(img: Image.Image) -> bool:
    return img.convert("L").getpixel((10, 10)) < 50


def image_pdf(imgs: list[Image.Image]) -> bytes:
    out = io.BytesIO()
    imgs[0].save(out, format="PDF", save_all=True, append_images=imgs[1:], resolution=150)
    return out.getvalue()


def merge_pdfs(*parts: bytes) -> bytes:
    merged = pdfium.PdfDocument.new()
    for part in parts:
        merged.import_pages(pdfium.PdfDocument(part))
    out = io.BytesIO()
    merged.save(out)
    return out.getvalue()


def image_bytes(imgs: list[Image.Image], fmt: str) -> bytes:
    out = io.BytesIO()
    if len(imgs) > 1:
        imgs[0].save(out, format=fmt, save_all=True, append_images=imgs[1:])
    else:
        imgs[0].save(out, format=fmt)
    return out.getvalue()


def scan_with_text_layer(img: Image.Image, text: str) -> bytes:
    """Strona-skan z warstwą tekstową, jak z kopiarki z wbudowanym OCR."""
    doc = pdfium.PdfDocument(image_pdf([img]))
    doc.import_pages(pdfium.PdfDocument(text_pdf([text])))
    page = doc[0]
    page.insert_obj(doc.page_as_xobject(1, doc).as_pageobject())
    page.gen_content()
    doc.del_page(1)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
