"""Narzędzia ewaluacji OCR (README 8.1): scan-sim i metryki tekstu."""

from __future__ import annotations

import json
import random

import pypdfium2 as pdfium
import pytest

from eval import ocr_text_metrics
from eval.ocr_text_metrics import compare, normalize
from eval.simulate_scans import degrade, in_split, simulate_pdf
from odwolania2json.ingest import pdf
from odwolania2json.models import OCRResult

from .pdf_factory import page_image, text_pdf

TEXT = "Odwolujacy wnosi o uwzglednienie odwolania\nNIP 9999284065, kwota 7500,00 zl"


def test_split_rule():
    assert in_split("przyklad_03", "holdout") and not in_split("przyklad_03", "dev")
    assert in_split("przyklad_04", "dev") and in_split("przyklad_04", "all")
    assert not in_split("negatywne", "all")


def test_degrade_is_deterministic():
    a = degrade(page_image(), random.Random(7))
    b = degrade(page_image(), random.Random(7))
    assert a[1] == b[1] and a[0].tobytes() == b[0].tobytes()


def test_simulated_scan_has_no_text_layer(tmp_path):
    src, dst = tmp_path / "a.pdf", tmp_path / "out" / "a.pdf"
    src.write_bytes(text_pdf([TEXT, TEXT]))
    manifest = simulate_pdf(src, dst, seed=0, dpi=100, key="a.pdf")
    doc = pdfium.PdfDocument(dst)
    infos = pdf.analyze(doc)
    assert len(infos) == 2 and len(manifest) == 2
    assert all(i.chars == 0 and i.image_coverage > 0.9 for i in infos)


def test_compare_counts_errors():
    perfect = compare("Zażółć gęślą 123", "Zażółć  gęślą\n123").summary()
    assert perfect["cer"] == 0 and perfect["diacritics_error"] == 0 and perfect["digits_error"] == 0
    ascii_only = compare("Zażółć 123", "Zazolc 128").summary()
    assert ascii_only["diacritics_error"] == 1.0
    assert ascii_only["digits_error"] == pytest.approx(1 / 3, abs=1e-4)
    assert ascii_only["wer"] == 1.0
    assert normalize(" a\n\tb ") == "a b"


def test_metrics_end_to_end(tmp_path, monkeypatch, capsys):
    original, scanned = tmp_path / "orig", tmp_path / "scan"
    (original / "przyklad_03").mkdir(parents=True)
    (original / "przyklad_03" / "pismo.pdf").write_bytes(text_pdf([TEXT]))
    simulate_pdf(
        original / "przyklad_03" / "pismo.pdf", scanned / "przyklad_03" / "pismo.pdf", 0, 100, "k"
    )

    class EchoOCR:
        name = "echo"

        def recognize(self, image_png: bytes) -> OCRResult:
            return OCRResult(TEXT, 0.99, "stop", cached=False)

    monkeypatch.setattr(ocr_text_metrics, "make_ocr_client", lambda app: EchoOCR())
    report_path = tmp_path / "report.json"
    argv = ["--original", str(original), "--scanned", str(scanned)]
    argv += ["--base-url", "http://x/v1", "--report", str(report_path)]
    assert ocr_text_metrics.main(argv) == 0
    report = json.loads(report_path.read_text("utf-8"))
    assert report["files"] == 1 and report["total"]["cer"] == 0
    assert report["per_file_kind"]["pismo"]["pages"] == 1
