"""Unit tests for chat_validator module."""

import json
import pytest
from api.services.chat_validator import ChatMessageError, parse_websocket_message


def test_valid_message_returns_chat_request():
    """A valid payload is parsed into a ChatRequest."""
    request = parse_websocket_message(
        json.dumps({"message": "How do I install Jenkins?", "provider": "openai"})
    )
    assert request.message == "How do I install Jenkins?"
    assert request.provider == "openai"


def test_missing_provider_defaults_to_local():
    """Provider falls back to 'local' when omitted."""
    request = parse_websocket_message(json.dumps({"message": "Hi"}))
    assert request.provider == "local"


def test_malformed_json_is_rejected():
    """Text that is not JSON raises a JSON format error."""
    with pytest.raises(ChatMessageError, match="Invalid JSON format."):
        parse_websocket_message("not json")


@pytest.mark.parametrize("payload", [[1, 2], "hi", 42, None])
def test_non_object_json_is_rejected(payload):
    """JSON that is not an object is rejected."""
    with pytest.raises(ChatMessageError, match="Expected JSON object."):
        parse_websocket_message(json.dumps(payload))


@pytest.mark.parametrize("payload", [{}, {"message": ""}, {"message": None}])
def test_empty_message_returns_none(payload):
    """A missing or empty message is skipped rather than rejected."""
    assert parse_websocket_message(json.dumps(payload)) is None


@pytest.mark.parametrize("message", [123, 0, False, [], {}, ["x"], {"text": "x"}, "   "])
def test_invalid_message_is_rejected(message):
    """Non-string or whitespace-only messages are rejected like the REST endpoint."""
    with pytest.raises(ChatMessageError, match="Expected a non-empty string."):
        parse_websocket_message(json.dumps({"message": message}))


@pytest.mark.parametrize("provider", [123, None, ["local"]])
def test_non_string_provider_is_rejected(provider):
    """A provider that is not a string is rejected."""
    with pytest.raises(ChatMessageError, match="Provider ID must be a string."):
        parse_websocket_message(json.dumps({"message": "Hi", "provider": provider}))
