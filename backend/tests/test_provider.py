import json

import httpx
import pytest
from pydantic import ValidationError

from app import llm
from app.config import Settings


def test_provider_retries_temporary_errors_and_captures_usage(monkeypatch):
    codes = iter([429, 503, 200])
    waits = []

    def response(request):
        assert request.headers["Authorization"] == "Bearer token-de-prueba"
        assert json.loads(request.content)["store"] is False
        status = next(codes)
        if status != 200:
            return httpx.Response(status, json={"error": {"code": "rate_limit_exceeded"}})
        return httpx.Response(200, json={
            "model": "gpt-4o-mini-2024-07-18",
            "choices": [{"message": {"content": '{"requirements":[]}'}}],
            "usage": {"prompt_tokens": 82, "completion_tokens": 9},
        })

    original = httpx.Client
    monkeypatch.setattr(llm.httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs))
    monkeypatch.setattr(llm.settings, "ai_api_key", "token-de-prueba")
    monkeypatch.setattr(llm.settings, "ai_mode", "live")
    monkeypatch.setattr(llm.settings, "ai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    result = llm.LLMService().generate("REQUIREMENTS", {"description": "Entrada sintética"})
    assert waits == [1, 2]
    assert result.input_tokens == 82 and result.output_tokens == 9
    assert result.model == "gpt-4o-mini-2024-07-18"
    assert not llm.retryable(httpx.Response(429, json={"error": {"code": "insufficient_quota"}}))


def test_provider_mode_requires_credential_for_live_and_honors_explicit_demo(tmp_path, monkeypatch):
    secret = tmp_path / "api-key"
    secret.write_text(" \n", encoding="utf-8")
    with pytest.raises(ValidationError, match="AI_API_KEY_FILE está vacío"):
        Settings(_env_file=None, ai_mode="live", ai_api_key_file=secret)
    with pytest.raises(ValidationError, match="AI_MODE=live requiere"):
        Settings(_env_file=None, ai_mode="live", ai_api_key="", ai_api_key_file=None)

    secret.write_text("token-de-prueba\n", encoding="utf-8")
    assert Settings(_env_file=None, ai_mode="live", ai_api_key_file=secret).uses_live_provider
    explicit_demo = Settings(_env_file=None, ai_mode="demo", ai_api_key="token-de-prueba")
    monkeypatch.setattr(llm, "settings", explicit_demo)
    result = llm.LLMService().generate("REQUIREMENTS", {"description": "Entrada sintética"})
    assert result.model == "demo"


def test_quota_codes_are_not_retried_or_echoed_verbatim():
    for code in llm.QUOTA_ERRORS:
        response = httpx.Response(429, json={"error": {"code": code, "message": "texto privado"}})
        assert not llm.retryable(response)
        assert "texto privado" not in llm.provider_message(response)
    assert not llm.retryable(httpx.Response(429, json={
        "error": {"code": "otro_limite", "type": "insufficient_quota"},
    }))
    assert llm.retryable(httpx.Response(429, text="Too many requests"))
    assert not llm.retryable(httpx.Response(401))


def test_settings_do_not_expose_key():
    key = "credencial-de-prueba"
    settings = Settings(_env_file=None, ai_mode="live", ai_api_key=key)
    assert key not in repr(settings)
    assert key not in settings.model_dump_json()
    with pytest.raises(ValidationError) as failure:
        Settings(_env_file=None, ai_mode="modo-invalido", ai_api_key=key)
    assert key not in str(failure.value)
