"""The NLP task must not accidentally use the explanation task's prompt/schema."""

import json

from backend.config import get_settings
from backend.services import gemini_client


class Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.body).encode()


def test_nlp_system_prompt_is_used_for_openai_compatible_requests(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", "https://example.invalid/v1")
    get_settings.cache_clear()
    captured = {}
    def send(request, timeout):
        captured.update(json.loads(request.data))
        captured["timeout"] = timeout
        return Response({"choices": [{"message": {"content": '{"rows": []}'}}]})
    monkeypatch.setattr(gemini_client.urllib.request, "urlopen", send)
    try:
        reply = gemini_client.call_structured("safe rows", system_instruction="Extract exact source fields.",
                                             response_schema={"type": "object"}, max_tokens=4096, timeout_seconds=30)
        assert reply == '{"rows": []}'
        assert captured["messages"][0]["content"] == "Extract exact source fields."
        assert captured["messages"][1]["content"] == "safe rows"
        assert captured["max_tokens"] == 4096
        assert captured["timeout"] == 30
    finally:
        get_settings.cache_clear()


def test_nlp_schema_and_system_prompt_are_used_for_gemini_requests(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "")
    monkeypatch.setenv("AI_BASE_URL", "")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()
    captured = {}
    def send(request, timeout):
        captured.update(json.loads(request.data))
        return Response({"candidates": [{"content": {"parts": [{"text": '{"rows": []}'}]}}]})
    monkeypatch.setattr(gemini_client.urllib.request, "urlopen", send)
    schema = {"type": "object", "properties": {"rows": {"type": "array"}}}
    try:
        reply = gemini_client.call_structured("safe rows", system_instruction="Exact extraction only.", response_schema=schema)
        assert reply == '{"rows": []}'
        assert captured["systemInstruction"]["parts"][0]["text"] == "Exact extraction only."
        assert captured["generationConfig"]["responseSchema"] == schema
    finally:
        get_settings.cache_clear()
