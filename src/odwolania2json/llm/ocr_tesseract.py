"""Lokalny OCR: Tesseract przez ``tesserocr`` (ADR-2, README 5.2). Własność: WP1.

Wheel ``tesserocr`` zawiera biblioteki Tesseracta i Leptoniki, więc wystarcza
``pip install -r requirements.txt``. Brakuje tylko pliku języka (``pol.traineddata``):
przy pierwszym użyciu pobieramy go z przypiętego adresu i sprawdzamy sumę SHA-256.

Instancje Tesseracta nie są bezpieczne wątkowo, więc każdy wątek bierze własną z puli.
``tesserocr`` zwalnia GIL na czas rozpoznawania, więc strony idą naprawdę równolegle.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import queue
import tempfile
import threading
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from ..models import OCRResult, OCRUnavailable
from ..registry import OcrConfig
from .ocr_client import OcrCache

# Równoległość daje pula stron w ingest; OpenMP w Tesseracie tylko by ją dławił.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

log = logging.getLogger(__name__)


class TesseractOcrClient:
    """Implementacja ``OCRClient`` dla lokalnego Tesseracta."""

    def __init__(self, cfg: OcrConfig, *, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.tess = cfg.tesseract
        self.data_dir = Path(self.tess.data_dir)
        self.name = f"tesseract/{self.tess.lang}"
        if self.tess.data_sha256:
            self.name += f"@{self.tess.data_sha256[:12]}"
        self._transport = transport
        self._idle: queue.SimpleQueue[Any] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._ready = False
        self._cache = OcrCache(
            cfg.cache_dir,
            {
                "backend": "tesseract",
                "lang": self.tess.lang,
                "traineddata": self.tess.data_sha256,
                "psm": self.tess.psm,
                "dpi": cfg.dpi,
            },
        )

    # --- OCRClient -----------------------------------------------------------------

    def recognize(self, image_png: bytes) -> OCRResult:
        return self._cache.recognize(image_png, self._call)

    # --- Tesseract -------------------------------------------------------------------

    def _call(self, image_png: bytes) -> dict[str, Any]:
        self._prepare()
        img = Image.open(io.BytesIO(image_png))
        img.load()
        api = self._acquire()
        try:
            api.SetImage(img)
            api.SetSourceResolution(self.cfg.dpi)
            text = api.GetUTF8Text()
            conf = api.MeanTextConf()
        except RuntimeError as exc:
            raise OCRUnavailable(f"Tesseract: {exc}") from exc
        finally:
            api.Clear()
            self._idle.put(api)
        confidence = conf / 100 if text.strip() and conf >= 0 else None
        return {"text": text, "confidence": confidence, "finish_reason": "stop"}

    def _acquire(self) -> Any:
        try:
            return self._idle.get_nowait()
        except queue.Empty:
            pass
        import tesserocr

        try:
            return tesserocr.PyTessBaseAPI(
                path=str(self.data_dir) + os.sep, lang=self.tess.lang, psm=self.tess.psm
            )
        except RuntimeError as exc:
            raise OCRUnavailable(f"Tesseract nie wystartował ({self.data_dir}): {exc}") from exc

    def _prepare(self) -> None:
        """Raz na proces: sprawdza ``tesserocr`` i plik języka, w razie potrzeby go pobiera."""
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return
            try:
                import tesserocr  # noqa: F401
            except ImportError as exc:
                raise OCRUnavailable(
                    f"brak pakietu tesserocr ({exc}); uruchom pip install -r requirements.txt"
                ) from exc
            ensure_traineddata(
                self.data_dir,
                self.tess.lang,
                self.tess.data_url,
                self.tess.data_sha256,
                transport=self._transport,
            )
            self._ready = True


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_traineddata(
    data_dir: Path,
    lang: str,
    url: str | None,
    sha256: str | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Zwraca ścieżkę ``<lang>.traineddata``; pobiera plik, jeśli go brak albo ma złą sumę."""
    path = data_dir / f"{lang}.traineddata"
    if path.exists() and (sha256 is None or _sha256(path) == sha256):
        return path
    if url is None:
        raise OCRUnavailable(f"brak {path} i nie podano ocr.tesseract.data_url")
    log.info("pobieram %s → %s", url, path)
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(transport=transport, follow_redirects=True, timeout=300) as http:
            resp = http.get(url)
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise OCRUnavailable(f"nie udało się pobrać {url}: {exc}") from exc
    if sha256 is not None and hashlib.sha256(resp.content).hexdigest() != sha256:
        raise OCRUnavailable(f"zła suma SHA-256 pliku z {url}")
    with tempfile.NamedTemporaryFile(dir=data_dir, suffix=".tmp", delete=False) as tmp:
        tmp.write(resp.content)
    os.replace(tmp.name, path)
    return path
