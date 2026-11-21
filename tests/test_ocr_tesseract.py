"""Lokalny Tesseract (README 5.2): plik języka, rozpoznanie, cache."""

from __future__ import annotations

import hashlib
import importlib.util

import httpx
import pypdfium2 as pdfium
import pytest

from odwolania2json.ingest import images, pdf
from odwolania2json.llm.ocr_tesseract import TesseractOcrClient, ensure_traineddata
from odwolania2json.models import OCRUnavailable
from odwolania2json.registry import load as load_config

from .conftest import CONFIG_DIR, REPO_ROOT
from .pdf_factory import text_pdf

PAYLOAD = b"traineddata-fake"
SHA = hashlib.sha256(PAYLOAD).hexdigest()
URL = "https://example.org/pol.traineddata"


def serve(payload: bytes = PAYLOAD, status: int = 200):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return httpx.Response(status, content=payload)

    return httpx.MockTransport(handler), calls


def test_traineddata_is_downloaded_once_and_verified(tmp_path):
    transport, calls = serve()
    path = ensure_traineddata(tmp_path / "td", "pol", URL, SHA, transport=transport)
    assert path.read_bytes() == PAYLOAD
    ensure_traineddata(tmp_path / "td", "pol", URL, SHA, transport=transport)
    assert len(calls) == 1


def test_traineddata_with_wrong_checksum_is_replaced(tmp_path):
    (tmp_path / "pol.traineddata").write_bytes(b"uszkodzony")
    transport, calls = serve()
    ensure_traineddata(tmp_path, "pol", URL, SHA, transport=transport)
    assert len(calls) == 1 and (tmp_path / "pol.traineddata").read_bytes() == PAYLOAD


def test_traineddata_errors_are_unavailable(tmp_path):
    with pytest.raises(OCRUnavailable, match="zła suma"):
        ensure_traineddata(tmp_path, "pol", URL, "0" * 64, transport=serve()[0])
    with pytest.raises(OCRUnavailable, match="nie udało się pobrać"):
        ensure_traineddata(tmp_path, "pol", URL, SHA, transport=serve(status=404)[0])
    with pytest.raises(OCRUnavailable, match="data_url"):
        ensure_traineddata(tmp_path, "pol", None, None)
    assert not (tmp_path / "pol.traineddata").exists()


DATA_DIR = REPO_ROOT / ".cache" / "tessdata"
needs_tesseract = pytest.mark.skipif(
    importlib.util.find_spec("tesserocr") is None or not (DATA_DIR / "pol.traineddata").exists(),
    reason="brak tesserocr albo .cache/tessdata/pol.traineddata (uruchom scripts/ocr_smoke.py)",
)


@needs_tesseract
def test_tesseract_reads_rendered_page(tmp_path):
    app, _ = load_config(CONFIG_DIR)
    cfg = app.ocr.model_copy(
        update={
            "cache_dir": str(tmp_path / "cache"),
            "tesseract": app.ocr.tesseract.model_copy(update={"data_dir": str(DATA_DIR)}),
        }
    )
    text = "Zamawiajacy w dniu 12 maja 2025 r.\nNIP 9999284065, kwota 7500,00 zl"
    doc = pdfium.PdfDocument(text_pdf([text]))
    png = images.to_png(images.fit(pdf.render(doc, 0, cfg.dpi), cfg.max_side_px))

    client = TesseractOcrClient(cfg)
    first = client.recognize(png)
    # dokładność cyfr mierzy eval/ocr_text_metrics.py; tu tylko, że silnik czyta tekst
    assert "Zamawiajacy w dniu" in first.text and "9999284065" in first.text
    assert first.confidence is not None and first.confidence > 0.8
    assert first.finish_reason == "stop" and not first.cached
    assert client.recognize(png).cached
