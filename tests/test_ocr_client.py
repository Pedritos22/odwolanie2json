"""Klient endpointu OCR (README 5.2) na httpx.MockTransport: bez sieci."""

from __future__ import annotations

import base64
import json
import math

import httpx
import pytest

from odwolania2json.llm.ocr_client import (
    FallbackOcrClient,
    VlmOcrClient,
    fit_png,
    make_ocr_client,
    markdown_to_text,
)
from odwolania2json.models import OCRResult, OCRUnavailable
from odwolania2json.registry import OcrConfig
from odwolania2json.registry import load as load_config

from .conftest import CONFIG_DIR

PNG = b"\x89PNG\r\n\x1a\nfake-image"


def cfg(tmp_path, endpoint: dict | None = None, **changes) -> OcrConfig:
    base = load_config(CONFIG_DIR)[0].ocr
    ep = {"base_url": "https://ocr.example.eu/v1/", "max_retries": 2} | (endpoint or {})
    update = {"enabled": True, "backend": "endpoint", "cache_dir": str(tmp_path / "cache")}
    update["endpoint"] = base.endpoint.model_copy(update=ep)
    return base.model_copy(update=update | changes)


def completion(content: str, logprobs=(-0.01, -0.05), finish="stop") -> dict:
    choice = {"message": {"role": "assistant", "content": content}, "finish_reason": finish}
    if logprobs is not None:
        choice["logprobs"] = {"content": [{"token": "x", "logprob": lp} for lp in logprobs]}
    return {"choices": [choice]}


class Server:
    """Atrapa endpointu: kolejne odpowiedzi z listy, zapis zapytań."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        status, body = item
        if isinstance(body, dict):
            return httpx.Response(status, json=body)
        return httpx.Response(status, text=body)

    def client(self, config: OcrConfig, api_key: str | None = "sekret") -> VlmOcrClient:
        return VlmOcrClient(
            config, api_key, transport=httpx.MockTransport(self), sleep=lambda s: None
        )


def test_request_and_response(tmp_path):
    server = Server((200, completion("# Tytuł\n\n**Odwołanie** z dnia 1 maja")))
    res = server.client(cfg(tmp_path)).recognize(PNG)
    assert res.text == "Tytuł\n\nOdwołanie z dnia 1 maja"
    assert res.confidence == round(math.exp(-0.03), 4)
    assert res.finish_reason == "stop" and not res.cached

    req = server.requests[0]
    assert req.url == "https://ocr.example.eu/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sekret"
    body = json.loads(req.content)
    assert body["model"] == "lightonocr-3-1b:latest"
    assert body["messages"][0]["content"][0]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )
    assert (body["temperature"], body["top_p"], body["seed"]) == (0.2, 0.9, 0)
    assert body["logprobs"] is True


def test_cache_avoids_second_request(tmp_path):
    server = Server((200, completion("tekst")))
    client = server.client(cfg(tmp_path))
    first, second = client.recognize(PNG), client.recognize(PNG)
    assert len(server.requests) == 1
    assert second.cached and second.text == first.text
    # inne parametry generowania = inny klucz cache
    server.client(cfg(tmp_path, endpoint={"temperature": 0.0})).recognize(PNG)
    assert len(server.requests) == 2


def test_cache_can_be_disabled(tmp_path):
    server = Server((200, completion("tekst")))
    client = server.client(cfg(tmp_path, cache_dir=None))
    client.recognize(PNG)
    client.recognize(PNG)
    assert len(server.requests) == 2


def test_transient_errors_are_retried(tmp_path):
    server = Server((503, "busy"), (429, "slow down"), (200, completion("ok")))
    assert server.client(cfg(tmp_path)).recognize(PNG).text == "ok"
    assert len(server.requests) == 3


def test_persistent_errors_raise_unavailable(tmp_path):
    server = Server((500, "boom"))
    with pytest.raises(OCRUnavailable, match="po 3 próbach"):
        server.client(cfg(tmp_path)).recognize(PNG)
    assert len(server.requests) == 3


def test_connection_error_raises_unavailable(tmp_path):
    server = Server(httpx.ConnectError("connection refused"))
    with pytest.raises(OCRUnavailable, match="ConnectError"):
        server.client(cfg(tmp_path)).recognize(PNG)


def test_bad_key_is_not_retried(tmp_path):
    server = Server((401, "unauthorized"))
    with pytest.raises(OCRUnavailable, match="OCR_API_KEY"):
        server.client(cfg(tmp_path), api_key=None).recognize(PNG)
    assert len(server.requests) == 1
    assert "authorization" not in server.requests[0].headers


def test_endpoint_without_logprobs(tmp_path):
    server = Server((400, "logprobs are not supported"), (200, completion("ok", logprobs=None)))
    client = server.client(cfg(tmp_path))
    res = client.recognize(PNG)
    assert res.text == "ok" and res.confidence is None
    assert "logprobs" not in json.loads(server.requests[1].content)


def test_malformed_response_raises_unavailable(tmp_path):
    server = Server((200, {"unexpected": True}))
    with pytest.raises(OCRUnavailable, match="niepoprawna odpowiedź"):
        server.client(cfg(tmp_path)).recognize(PNG)


def test_make_ocr_client(monkeypatch, tmp_path):
    app = load_config(CONFIG_DIR)[0]
    assert (
        make_ocr_client(
            app.model_copy(update={"ocr": app.ocr.model_copy(update={"enabled": False})})
        )
        is None
    )
    assert make_ocr_client(app).name.startswith("tesseract/pol@")  # domyślny backend w repo
    monkeypatch.setenv("OCR_API_KEY", "k")
    client = make_ocr_client(app.model_copy(update={"ocr": cfg(tmp_path, fallback=None)}))
    assert client is not None and client.name.startswith("lightonocr-3-1b:latest@b6457f4912f0")
    # z zapasem: endpoint, a za nim Tesseract
    both = make_ocr_client(app.model_copy(update={"ocr": cfg(tmp_path)}))
    assert isinstance(both, FallbackOcrClient) and both.fallback.name.startswith("tesseract/")
    # adres ${OCR_BASE_URL} bez zmiennej w .env: od razu Tesseract
    monkeypatch.delenv("OCR_BASE_URL", raising=False)
    unset = cfg(tmp_path, endpoint={"base_url": "${OCR_BASE_URL}"})
    assert make_ocr_client(app.model_copy(update={"ocr": unset})).name.startswith("tesseract/")


# --- Markdown → tekst --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("## Odwołanie\n\nTreść", "Odwołanie\n\nTreść"),
        ("**Zamawiający:** Gmina", "Zamawiający: Gmina"),
        ("*reprezentowany przez radcę*", "reprezentowany przez radcę"),
        ("e-mail: jan_kowalski@firma.example, 2 * 3", "e-mail: jan_kowalski@firma.example, 2 * 3"),
        (
            "| NIP | 9999284065 |\n|---|---|\n| KRS | 0000123456 |",
            "NIP  9999284065\nKRS  0000123456",
        ),
        (
            "<table><tr><th>Kwota</th><th>Tytuł</th></tr>"
            "<tr><td>7 500,00 zł</td><td>Wpis od<br>odwołania</td></tr></table>",
            "Kwota  Tytuł\n7 500,00 zł  Wpis od odwołania",
        ),
        ("Strona 1<br/>Strona 2", "Strona 1\nStrona 2"),
        ("![image](image_1.png)120,40,300,90\nTekst", "Tekst"),
        ("[KIO](https://www.uzp.gov.pl) i AT&amp;T", "KIO i AT&T"),
        ("art. 513 pkt 1\\.", "art. 513 pkt 1."),
        ("przypis$^{1}$ w tekście", "przypis1 w tekście"),
        ("> cytat\n---\nkoniec", "cytat\n\nkoniec"),
        ("a\n\n\n\n\nb   ", "a\n\nb"),
        ("Zamawiający", "Zamawiający"),
    ],
    ids=[
        "heading",
        "bold",
        "italic",
        "underscore-and-asterisk-kept",
        "pipe-table",
        "html-table",
        "br",
        "image-with-bbox",
        "link-and-entity",
        "escape",
        "superscript",
        "quote-and-rule",
        "blank-lines",
        "nfc",
    ],
)
def test_markdown_to_text(markdown, text):
    assert markdown_to_text(markdown) == text


def test_logprobs_fallback_does_not_use_up_retries(tmp_path):
    server = Server((400, "logprobs are not supported"), (200, completion("ok", logprobs=None)))
    assert server.client(cfg(tmp_path, endpoint={"max_retries": 0})).recognize(PNG).text == "ok"


# --- zapas lokalny i rozmiar obrazu --------------------------------------------------------


class FakeOcr:
    def __init__(self, name, *results):
        self.name, self.results, self.calls = name, list(results), 0

    def recognize(self, image_png):
        self.calls += 1
        item = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(item, Exception):
            raise item
        return OCRResult(text=item, confidence=None, finish_reason="stop", cached=False)


def test_fallback_on_empty_text_only_for_that_page():
    primary, local = FakeOcr("vlm", "", "Strona 2"), FakeOcr("tess", "lokalnie")
    client = FallbackOcrClient(primary, local)
    assert client.recognize(PNG).text == "lokalnie"
    assert client.recognize(PNG).text == "Strona 2"  # endpoint dalej w użyciu
    assert (primary.calls, local.calls) == (2, 1)


def test_fallback_after_outage_skips_endpoint_for_the_rest_of_the_run():
    primary, local = FakeOcr("vlm", OCRUnavailable("timeout")), FakeOcr("tess", "lokalnie")
    client = FallbackOcrClient(primary, local)
    assert [client.recognize(PNG).text for _ in range(3)] == ["lokalnie"] * 3
    assert (primary.calls, local.calls) == (1, 3)


def test_endpoint_gets_image_scaled_to_max_side(tmp_path):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2480, 3508), "white").save(buf, format="PNG")
    big = buf.getvalue()
    with Image.open(io.BytesIO(fit_png(big, 1540))) as small:
        assert max(small.size) == 1540
    assert fit_png(big, None) is big
    assert fit_png(PNG, 1540) == PNG  # nieczytelne bajty bez zmian
    server = Server((200, completion("tekst")))
    server.client(cfg(tmp_path, endpoint={"max_side_px": 1540})).recognize(big)
    url = json.loads(server.requests[0].content)["messages"][0]["content"][0]["image_url"]["url"]
    sent = base64.b64decode(url.split(",", 1)[1])
    with Image.open(io.BytesIO(sent)) as img:
        assert max(img.size) == 1540
