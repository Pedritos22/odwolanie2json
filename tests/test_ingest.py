"""Ingest (README 5.2): formaty, routing stron do OCR, odporność OCR. Bez sieci i bez modeli."""

from __future__ import annotations

import hashlib
import io
import threading
from collections.abc import Callable

import pytest
from PIL import Image

from odwolania2json import ingest
from odwolania2json.ingest import formats, images, pdf
from odwolania2json.ingest.ocr_page import _merge_halves, ocr_image
from odwolania2json.ingest.quality import repeated_tail, text_quality
from odwolania2json.models import OCRResult, OCRUnavailable
from odwolania2json.registry import load as load_config

from .conftest import CONFIG_DIR
from .pdf_factory import (
    image_bytes,
    image_pdf,
    is_upright,
    merge_pdfs,
    page_image,
    scan_with_text_layer,
    text_pdf,
)

GOOD = (
    "Zamawiajacy w dniu 12 maja 2025 r. dokonal wyboru oferty, ktora nie spelnia wymagan.\n"
    "Odwolujacy wnosi o uwzglednienie odwolania oraz nakazanie powtorzenia czynnosci badania.\n"
    "Na podstawie art. 513 pkt 1 ustawy z dnia 11 wrzesnia 2019 r. wnosze o zmiane decyzji."
)
GARBAGE = "#@ ~~ ^^ |l|1 ;; @@@ xx3$ q9z# ¦¦ ¬¬ %% ** ++ ==="


@pytest.fixture
def app():
    cfg, _ = load_config(CONFIG_DIR)
    return cfg


def ocr_cfg(app, **changes):
    return app.model_copy(update={"ocr": app.ocr.model_copy(update=changes)})


class FakeOCR:
    name = "fake-ocr"

    def __init__(self, respond: Callable[[Image.Image], OCRResult]):
        self.respond = respond
        self.sizes: list[tuple[int, int]] = []
        self._lock = threading.Lock()

    def recognize(self, image_png: bytes) -> OCRResult:
        img = Image.open(io.BytesIO(image_png))
        with self._lock:
            self.sizes.append(img.size)
        return self.respond(img)


def result(text: str, confidence: float | None = 0.97, finish: str = "stop") -> OCRResult:
    return OCRResult(text=text, confidence=confidence, finish_reason=finish, cached=False)


def write(tmp_path, name: str, data: bytes):
    root = tmp_path / "input"
    path = root / "case1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, root


# --- formaty -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "mime"),
    [
        (text_pdf(["x"]), formats.PDF),
        (b"\xef\xbb\xbfjunk\n" + text_pdf(["x"]), formats.PDF),
        (image_bytes([page_image()], "PNG"), formats.PNG),
        (image_bytes([page_image()], "JPEG"), formats.JPEG),
        (image_bytes([page_image()], "TIFF"), formats.TIFF),
        (b"PK\x03\x04 docx", formats.UNKNOWN),
        (b"", formats.UNKNOWN),
    ],
    ids=["pdf", "pdf-junk-prefix", "png", "jpeg", "tiff", "zip", "empty"],
)
def test_detect_by_content(data, mime):
    assert formats.detect(data) == mime


# --- routing stron ---------------------------------------------------------------


def test_text_pdf_never_calls_ocr(tmp_path, app):
    data = text_pdf([GOOD, GOOD])
    path, root = write(tmp_path, "bez_rozszerzenia", data)
    client = FakeOCR(lambda img: pytest.fail("OCR wywołany dla strony z tekstem"))
    doc = ingest.load(path, root, app, client)
    assert [p.source for p in doc.pages] == ["text_layer", "text_layer"]
    assert "wyboru oferty" in doc.pages[0].text
    assert doc.flags == frozenset()
    assert doc.sha256 == hashlib.sha256(data).hexdigest()
    assert doc.rel_path.as_posix() == "case1/bez_rozszerzenia"
    assert doc.mime == formats.PDF


def test_scan_pages_go_to_ocr(tmp_path, app):
    path, root = write(tmp_path, "skan.pdf", image_pdf([page_image(), page_image()]))
    client = FakeOCR(lambda img: result(GOOD, confidence=0.93))
    doc = ingest.load(path, root, app, client)
    assert [p.source for p in doc.pages] == ["ocr", "ocr"]
    assert doc.pages[1].text == GOOD and doc.pages[1].ocr_confidence == 0.93
    assert doc.flags == {"OCR"}
    assert all(max(size) == app.ocr.max_side_px for size in client.sizes)


def test_mixed_pdf_routes_per_page(tmp_path, app):
    data = merge_pdfs(text_pdf([GOOD]), image_pdf([page_image()]))
    path, root = write(tmp_path, "mieszany.pdf", data)
    doc = ingest.load(path, root, app, FakeOCR(lambda img: result(GOOD)))
    assert [p.source for p in doc.pages] == ["text_layer", "ocr"]


def test_needs_ocr_rules(app):
    page = lambda chars, cov, text=GOOD, objects=True: pdf.PageInfo(0, text, chars, cov, objects)  # noqa: E731
    reocr = app.ocr.model_copy(update={"scanned_page_policy": "reocr"})
    keep = app.ocr.model_copy(update={"scanned_page_policy": "keep_text_layer"})
    assert (
        app.ocr.scanned_page_policy == "keep_text_layer"
    )  # domyślnie dobra warstwa tekstu zostaje
    assert not ingest.needs_ocr(page(500, 0.0), reocr)  # zwykła strona z tekstem
    assert not ingest.needs_ocr(page(30, 0.2), reocr)  # mało tekstu, mały obraz (podpis, logo)
    assert ingest.needs_ocr(page(0, 0.0), reocr)  # brak tekstu, ale coś jest (np. tekst w krzywych)
    assert not ingest.needs_ocr(page(0, 0.0, "", objects=False), reocr)  # pusta strona
    assert ingest.needs_ocr(page(500, 1.0), reocr)  # skan z warstwą skanera
    assert not ingest.needs_ocr(page(500, 1.0), keep)
    assert ingest.needs_ocr(page(500, 1.0, GARBAGE), keep)  # zła warstwa skanera
    assert ingest.needs_ocr(page(40, 1.0), keep)


# --- obrazy ----------------------------------------------------------------------


def test_png_without_extension_and_multipage_tiff(tmp_path, app):
    client = FakeOCR(lambda img: result(GOOD))
    path, root = write(tmp_path, "a81c", image_bytes([page_image()], "PNG"))
    assert [p.source for p in ingest.load(path, root, app, client).pages] == ["ocr"]
    path, root = write(tmp_path, "skan.tif", image_bytes([page_image(), page_image()], "TIFF"))
    doc = ingest.load(path, root, app, client)
    assert doc.mime == formats.TIFF and len(doc.pages) == 2


def test_exif_orientation_is_applied():
    img = Image.new("RGB", (200, 100), "white")
    exif = Image.Exif()
    exif[0x0112] = 6  # obrót o 90° w EXIF (zdjęcie z telefonu)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    assert images.frames(buf.getvalue())[0].size == (100, 200)


def test_unknown_format_is_a_negative_not_an_error(tmp_path, app):
    path, root = write(tmp_path, "x.docx", b"PK\x03\x04 nie pdf")
    doc = ingest.load(path, root, app, None)
    assert doc.pages == [] and "NIEZNANY_FORMAT" in doc.flags
    assert ingest.unreadable_message(doc) is None


# --- brak OCR i awaria endpointu ---------------------------------------------------


def test_scan_without_ocr_client_is_flagged(tmp_path, app):
    path, root = write(tmp_path, "skan.pdf", image_pdf([page_image()]))
    doc = ingest.load(path, root, app, None)
    assert {"OCR_WYLACZONY", "PUSTY_TEKST"} <= doc.flags
    assert "wyłączony" in ingest.unreadable_message(doc)


def test_endpoint_failure_stops_after_first_page(tmp_path, app):
    path, root = write(tmp_path, "skan.pdf", image_pdf([page_image()] * 3))

    def down(img):
        raise OCRUnavailable("connection refused")

    client = FakeOCR(down)
    doc = ingest.load(path, root, ocr_cfg(app, concurrency=1), client)
    assert len(client.sizes) == 1
    assert {"OCR_NIEDOSTEPNY", "PUSTY_TEKST"} <= doc.flags
    assert all(p.flags == {"OCR_NIEDOSTEPNY"} for p in doc.pages)
    assert "niedostępny" in ingest.unreadable_message(doc)


def test_text_layer_survives_ocr_failure(tmp_path, app):
    """Skan z warstwą skanera: przy awarii OCR zostaje warstwa tekstowa."""
    path, root = write(tmp_path, "skan.pdf", scan_with_text_layer(page_image(), GOOD))

    def down(img):
        raise OCRUnavailable("timeout")

    reocr = app.model_copy(
        update={"ocr": app.ocr.model_copy(update={"scanned_page_policy": "reocr"})}
    )
    doc = ingest.load(path, root, reocr, FakeOCR(down))
    assert doc.pages[0].source == "text_layer" and "wyboru oferty" in doc.pages[0].text
    assert doc.pages[0].flags == {"OCR_NIEDOSTEPNY"}
    assert ingest.unreadable_message(doc) is None


# --- odporność OCR strony ----------------------------------------------------------


def test_upside_down_scan_is_rotated(app):
    upside_down = images.rotate(page_image(), 180)
    client = FakeOCR(lambda img: result(GOOD if is_upright(img) else GARBAGE))
    out = ocr_image(upside_down, client, app.ocr)
    assert out.text == GOOD
    assert out.flags == {"OCR_OBROT_180"}
    assert len(client.sizes) == 2  # bez zbędnych prób 90° i 270°


def test_low_confidence_page_is_rotated_even_when_text_looks_fine(app):
    # odwrócona strona: tekst przechodzi próg „jakości”, ale pewność OCR jest niska (scan-sim)
    upside_down = images.rotate(page_image(), 180)
    client = FakeOCR(
        lambda img: result(GOOD) if is_upright(img) else result(GOOD + " zzz", confidence=0.25)
    )
    out = ocr_image(upside_down, client, app.ocr)
    assert out.text == GOOD
    assert out.flags == {"OCR_OBROT_180"}


def test_rotations_can_be_disabled(app):
    client = FakeOCR(lambda img: result(GARBAGE))
    out = ocr_image(page_image(), client, app.ocr.model_copy(update={"try_rotations": False}))
    assert out.text == GARBAGE and len(client.sizes) == 1


def test_loop_is_retried_on_halves(app):
    full = page_image()
    loop_text = "Wstep\n" + "Zamawiajacy powtarza ten sam wiersz\n" * 40

    def respond(img):
        if img.size[1] == full.size[1]:
            return result(loop_text, finish="length")
        top = img.crop((0, 0, 10, 10)).convert("L").getpixel((5, 5)) < 50
        return result(
            "Wiersz pierwszy\nWiersz wspolny" if top else "Wiersz wspolny\nWiersz ostatni"
        )

    out = ocr_image(full, FakeOCR(respond), app.ocr.model_copy(update={"try_rotations": False}))
    assert out.text == "Wiersz pierwszy\nWiersz wspolny\nWiersz ostatni"
    assert out.flags == {"OCR_POLOWKI"}


def test_persistent_loop_is_trimmed_and_flagged(app):
    loop_text = "Naglowek strony\n" + "ten sam wiersz w kolko i w kolko\n" * 30
    client = FakeOCR(lambda img: result(loop_text, finish="length"))
    cfg = app.ocr.model_copy(update={"try_rotations": False})
    out = ocr_image(page_image(), client, cfg)
    assert "OCR_PETLA" in out.flags and "OCR_POLOWKI" in out.flags
    assert out.text.count("ten sam wiersz") <= 2
    no_split = ocr_image(page_image(), client, cfg.model_copy(update={"split_on_loop": False}))
    assert no_split.flags == {"OCR_PETLA"}
    assert no_split.text == "Naglowek strony\nten sam wiersz w kolko i w kolko"


def test_low_confidence_is_flagged(app):
    out = ocr_image(page_image(), FakeOCR(lambda img: result(GOOD, confidence=0.5)), app.ocr)
    assert out.flags == {"OCR_NISKA_PEWNOSC"} and out.confidence == 0.5


# --- jakość tekstu -------------------------------------------------------------------


def test_text_quality_separates_text_from_garbage(app):
    words = app.ocr.quality.common_words
    polish = (
        "Zamawiający w dniu 12 maja 2025 r. dokonał wyboru oferty, która nie spełnia wymagań SWZ."
    )
    assert text_quality(polish, words) > 0.9
    assert text_quality(GARBAGE, words) < app.ocr.min_quality
    assert text_quality("(cid:12)(cid:45)(cid:77) (cid:1)", words) == 0.0
    assert text_quality("", words) == 0.0
    # formularz z powtarzalnymi etykietami nie jest pętlą
    form = "\n".join(f"Pole {i}: wartość {i * 7}, kwota {i}0,00 zł" for i in range(30))
    assert text_quality(form, words) > app.ocr.min_quality


def test_repeated_tail():
    assert repeated_tail("a\n" + "ta sama linia\n" * 6) == len("a\nta sama linia\n")
    assert repeated_tail("x" + "abcdefghij klmnopqrst " * 6) is not None
    assert repeated_tail(GOOD) is None


def test_merge_halves_drops_overlap():
    assert _merge_halves("a\nb\nc", "b\nc\nd") == "a\nb\nc\nd"
    assert _merge_halves("a\nb", "c\nd") == "a\nb\nc\nd"


# --- dane organizatora: strażnik regresji F1 (README 5.2, WP1) ----------------------


def _routed(path, cfg) -> list[bool]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(path)
    try:
        return [ingest.needs_ocr(info, cfg) for info in pdf.analyze(doc)]
    finally:
        doc.close()


def test_no_page_of_organizer_documents_goes_to_ocr(organizer_data, app):
    """Każdy PDF ze sprawy, który ma JSON referencyjny, czytamy wyłącznie z warstwy tekstowej."""
    routed = []
    cases = sorted((organizer_data / "dane").glob("przyklad_*"))
    assert len(cases) == 60
    for case in cases:
        for pdf_path in sorted(case.glob("*.pdf")):
            routed += [
                f"{pdf_path.relative_to(organizer_data)}:{i + 1}"
                for i, r in enumerate(_routed(pdf_path, app.ocr))
                if r
            ]
    # w sprawach leżą też negatywy z warstwą tekstową (README 3.2): one też nie idą do OCR
    assert routed == []


def test_every_page_of_real_scans_goes_to_ocr(organizer_data, app):
    scans = [
        "dane/negatywne/1648041143_1647951357decyzja-ministrasportu-pzn.pdf",
        "dane/negatywne/Decyzja-Ministra-Sportu-i-Turystyki1.pdf",
        "dane/negatywne/Minister-Sprawiedliwosci-pismo-RDSSP-z-11.03.2024-r..pdf",
        "szablon-aplikacja/input/case1/przyklad odwolanie.pdf",
    ]
    for rel in scans:
        assert all(_routed(organizer_data / rel, app.ocr)), rel


def test_endpoint_failure_during_rotations_keeps_first_result(app):
    answers = iter([result(GARBAGE)])

    def respond(img):
        try:
            return next(answers)
        except StopIteration:
            raise OCRUnavailable("timeout") from None

    out = ocr_image(page_image(), FakeOCR(respond), app.ocr)
    assert out.text == GARBAGE and out.flags == frozenset()


def test_endpoint_failure_on_halves_keeps_trimmed_page(app):
    loop_text = "Naglowek strony\n" + "ten sam wiersz w kolko i w kolko\n" * 30
    answers = iter([result(loop_text, finish="length")])

    def respond(img):
        try:
            return next(answers)
        except StopIteration:
            raise OCRUnavailable("timeout") from None

    cfg = app.ocr.model_copy(update={"try_rotations": False})
    out = ocr_image(page_image(), FakeOCR(respond), cfg)
    assert out.text == "Naglowek strony\nten sam wiersz w kolko i w kolko"
    assert out.flags == {"OCR_PETLA"}


def test_ocr_corrections_from_config(app):
    assert ingest.correct_ocr("Nordenix Sp. Z 0.0. i Olszewski £ Partnerzy", app.ocr) == (
        "Nordenix Sp. z o.o. i Olszewski & Partnerzy"
    )


def test_letter_spaced_headings_are_joined():
    assert pdf.join_spaced_capitals("P E Ł N O M O C N I C T W O\nK R S 123") == (
        "PEŁNOMOCNICTWO\nK R S 123"
    )
