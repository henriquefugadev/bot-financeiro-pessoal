import json

import httpx
import pytest

from app.services.extractor import ExtractionError, GeminiExtractor, parse_model_json


def gemini_ok(data: dict, thought: bool = False) -> dict:
    parts = [{"text": json.dumps(data)}]
    if thought:
        parts.insert(0, {"text": "pensando...", "thought": True})
    return {
        "candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 500},
    }


def make_extractor(handler, models=("modelo-a", "modelo-b")):
    calls = []

    def recorder(request: httpx.Request):
        calls.append(request)
        return handler(request, len(calls))

    client = httpx.Client(transport=httpx.MockTransport(recorder))
    return GeminiExtractor("chave", list(models), client=client), calls


def test_sends_inline_image_and_schema(nota2):
    extractor, calls = make_extractor(lambda req, n: httpx.Response(200, json=gemini_ok(nota2, thought=True)))
    result = extractor.extract(b"\xff\xd8fake-jpeg")

    assert result.model == "modelo-a"
    assert len(result.extraction.items) == 8
    req = calls[0]
    assert req.url.path.endswith("/models/modelo-a:generateContent")
    assert req.headers["x-goog-api-key"] == "chave"
    body = json.loads(req.content)
    parts = body["contents"][0]["parts"]
    assert parts[1]["inline_data"]["mime_type"] == "image/jpeg"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "responseSchema" in body["generationConfig"]


def test_falls_back_to_next_model_on_quota(nota2):
    def handler(req, n):
        if "modelo-a" in req.url.path:
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return httpx.Response(200, json=gemini_ok(nota2))

    extractor, calls = make_extractor(handler)
    assert extractor.extract(b"img").model == "modelo-b"
    assert len(calls) == 2


def test_retries_without_schema_on_400(nota2):
    def handler(req, n):
        body = json.loads(req.content)
        if "responseSchema" in body["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "Invalid schema"}})
        return httpx.Response(200, json=gemini_ok(nota2))

    extractor, calls = make_extractor(handler)
    assert extractor.extract(b"img").model == "modelo-a"
    assert len(calls) == 2


def test_invalid_key_is_reported():
    extractor, _ = make_extractor(
        lambda req, n: httpx.Response(400, json={"error": {"message": "API key not valid"}})
    )
    with pytest.raises(ExtractionError, match="chave do Gemini"):
        extractor.extract(b"img")


def test_all_models_exhausted():
    extractor, calls = make_extractor(lambda req, n: httpx.Response(429, json={}))
    with pytest.raises(ExtractionError, match="cota"):
        extractor.extract(b"img")
    assert len(calls) == 2


def test_blocked_prompt():
    extractor, _ = make_extractor(
        lambda req, n: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
    )
    with pytest.raises(ExtractionError, match="SAFETY"):
        extractor.extract(b"img")


def test_parse_model_json_tolerates_fences_and_noise():
    assert parse_model_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_model_json('Aqui está: {"a": 2} fim') == {"a": 2}
    with pytest.raises(ExtractionError):
        parse_model_json("sem json nenhum")
