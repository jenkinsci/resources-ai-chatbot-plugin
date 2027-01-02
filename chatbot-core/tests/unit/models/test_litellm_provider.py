"""Tests for the LiteLLM provider adapter."""

import asyncio
from types import SimpleNamespace

import pytest

from api.models.litellm import LiteLLMProvider
from api.models.llm_provider import INCOMPLETE_STREAM


def test_provider_rejects_missing_model():
    """A hosted provider cannot be created without a model path."""
    with pytest.raises(ValueError, match="model is required"):
        LiteLLMProvider(model="")


def test_generate_passes_request_configuration(monkeypatch):
    """Synchronous generation forwards model and request-scoped credentials."""
    calls = []

    def completion(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="reply"))]
        )

    monkeypatch.setattr(
        "api.models.litellm.provider.completion",
        completion,
    )
    provider = LiteLLMProvider(
        model="groq/llama-3.3-70b-versatile",
        api_key="test-key",
        api_base="https://example.test/v1",
        timeout=30,
    )

    result = provider.generate("hello", max_tokens=12)

    assert result == "reply"
    assert calls == [{
        "model": "groq/llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": "hello"}],
        "api_key": "test-key",
        "api_base": "https://example.test/v1",
        "max_tokens": 12,
        "timeout": 30,
    }]


def _content_chunk(content, finish_reason=None):
    """Build a streaming chunk with one choice."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
        ]
    )


def _collect_stream(monkeypatch, chunks):
    """Collect the tokens generate_stream yields for the given chunks."""
    async def stream_response(**_kwargs):
        for chunk in chunks:
            yield chunk

    async def acompletion(**_kwargs):
        return stream_response()

    monkeypatch.setattr(
        "api.models.litellm.provider.acompletion",
        acompletion,
    )
    provider = LiteLLMProvider(model="gemini/gemini-3-flash-preview")

    async def collect_tokens():
        return [
            token
            async for token in provider.generate_stream("hello", max_tokens=12)
        ]

    return asyncio.run(collect_tokens())


def test_generate_stream_yields_content(monkeypatch):
    """Streaming generation yields only non-empty content deltas."""
    chunks = [
        SimpleNamespace(choices=[]),
        _content_chunk("one"),
        _content_chunk(" two"),
        _content_chunk(None, finish_reason="stop"),
    ]

    assert _collect_stream(monkeypatch, chunks) == ["one", " two"]


def test_generate_stream_marks_cut_stream_incomplete(monkeypatch):
    """A stream cut before its finish_reason ends with the incomplete marker."""
    chunks = [
        _content_chunk("Partial"),
        _content_chunk(" answer"),
    ]

    tokens = _collect_stream(monkeypatch, chunks)

    assert tokens[:-1] == ["Partial", " answer"]
    assert tokens[-1] is INCOMPLETE_STREAM


def test_generate_stream_marks_token_limit_incomplete(monkeypatch):
    """A stream that ends with finish_reason "length" is cut off as well."""
    chunks = [
        _content_chunk("Partial"),
        _content_chunk(" answer", finish_reason="length"),
    ]

    tokens = _collect_stream(monkeypatch, chunks)

    assert tokens[:-1] == ["Partial", " answer"]
    assert tokens[-1] is INCOMPLETE_STREAM
