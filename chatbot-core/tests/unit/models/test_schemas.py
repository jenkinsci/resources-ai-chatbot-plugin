"""Unit tests for query type utility functions in api/models/schemas.py."""
import pytest
from pydantic import ValidationError
from api.config.loader import CONFIG, get_max_message_length, DEFAULT_MAX_MESSAGE_LENGTH

from api.models.schemas import (
    QueryType,
    is_valid_query_type,
    str_to_query_type,
    try_str_to_query_type,
    ChatRequest,
)


def test_chat_request_accepts_message_at_max_length():
    """Test that ChatRequest accepts a message exactly at the limit."""
    message = "a" * get_max_message_length()
    assert ChatRequest(message=message).message == message


def test_chat_request_rejects_message_over_max_length():
    """Test that ChatRequest rejects a message one character over the limit."""
    message = "a" * (get_max_message_length() + 1)
    with pytest.raises(ValidationError):
        ChatRequest(message=message)


def test_chat_request_still_rejects_whitespace_only_message():
    """Test that the existing empty-message validation still works"""
    with pytest.raises(ValidationError):
        ChatRequest(message="   ")



@pytest.mark.parametrize("value", [10, 10.0])
def test_chat_request_uses_configured_max_length(monkeypatch, value):
    """Test that a configured chat.max_message_length is applied."""
    monkeypatch.setitem(CONFIG, "chat", {"max_message_length": value})
    assert isinstance(get_max_message_length(), int)
    assert ChatRequest(message="a" * 10).message == "a" * 10
    with pytest.raises(ValidationError):
        ChatRequest(message="a" * 11)


def test_max_message_length_falls_back_to_default(monkeypatch):
    """Test that the default is used when chat config is missing."""
    monkeypatch.delitem(CONFIG, "chat", raising=False)
    assert get_max_message_length() == DEFAULT_MAX_MESSAGE_LENGTH


@pytest.mark.parametrize("chat", [None, [], "invalid"])
def test_invalid_chat_section_uses_default(monkeypatch, chat):
    """An empty YAML chat section loads as None."""
    monkeypatch.setitem(CONFIG, "chat", chat)
    assert get_max_message_length() == DEFAULT_MAX_MESSAGE_LENGTH


@pytest.mark.parametrize(
    "value",
    [None, "invalid", True, [], {}, 0, -1, 5000.5, float("inf"), float("-inf"), float("nan")],
)
def test_invalid_max_message_length_uses_default(monkeypatch, value):
    """Invalid YAML values must not break message validation."""
    monkeypatch.setitem(CONFIG, "chat", {"max_message_length": value})
    assert get_max_message_length() == DEFAULT_MAX_MESSAGE_LENGTH
    ChatRequest(message="a" * DEFAULT_MAX_MESSAGE_LENGTH)
    with pytest.raises(ValidationError):
        ChatRequest(message="a" * (DEFAULT_MAX_MESSAGE_LENGTH + 1))


def test_is_valid_query_type_returns_true_for_simple():
    """Test that is_valid_query_type returns True for SIMPLE."""
    assert is_valid_query_type("SIMPLE") is True



def test_is_valid_query_type_returns_true_for_multi():
    """Test that is_valid_query_type returns True for MULTI."""
    assert is_valid_query_type("MULTI") is True


def test_is_valid_query_type_returns_false_for_invalid():
    """Test that is_valid_query_type returns False for invalid strings."""
    assert is_valid_query_type("INVALID") is False


def test_is_valid_query_type_returns_false_for_empty_string():
    """Test that is_valid_query_type returns False for empty string."""
    assert is_valid_query_type("") is False


def test_is_valid_query_type_case_sensitive():
    """Test that is_valid_query_type is case sensitive."""
    assert is_valid_query_type("simple") is False
    assert is_valid_query_type("multi") is False


def test_str_to_query_type_converts_simple():
    """Test that str_to_query_type converts SIMPLE to QueryType.SIMPLE."""
    assert str_to_query_type("SIMPLE") == QueryType.SIMPLE


def test_str_to_query_type_converts_multi():
    """Test that str_to_query_type converts MULTI to QueryType.MULTI."""
    assert str_to_query_type("MULTI") == QueryType.MULTI


def test_str_to_query_type_raises_value_error_for_invalid():
    """Test that str_to_query_type raises ValueError for invalid input."""
    with pytest.raises(ValueError, match="Invalid query type: UNKNOWN"):
        str_to_query_type("UNKNOWN")


def test_str_to_query_type_raises_value_error_for_empty():
    """Test that str_to_query_type raises ValueError for empty string."""
    with pytest.raises(ValueError):
        str_to_query_type("")


def test_try_str_to_query_type_returns_simple(mocker):
    """Test that try_str_to_query_type returns SIMPLE for valid input."""
    mock_logger = mocker.MagicMock()
    result = try_str_to_query_type("SIMPLE", mock_logger)
    assert result == QueryType.SIMPLE
    mock_logger.info.assert_not_called()


def test_try_str_to_query_type_returns_multi(mocker):
    """Test that try_str_to_query_type returns MULTI for valid input."""
    mock_logger = mocker.MagicMock()
    result = try_str_to_query_type("MULTI", mock_logger)
    assert result == QueryType.MULTI
    mock_logger.info.assert_not_called()


def test_try_str_to_query_type_falls_back_to_multi_on_invalid(mocker):
    """Test that try_str_to_query_type falls back to MULTI for invalid input."""
    mock_logger = mocker.MagicMock()
    result = try_str_to_query_type("INVALID", mock_logger)
    assert result == QueryType.MULTI


def test_try_str_to_query_type_logs_warning_on_invalid(mocker):
    """Test that try_str_to_query_type logs a warning for invalid input."""
    mock_logger = mocker.MagicMock()
    try_str_to_query_type("INVALID", mock_logger)
    mock_logger.info.assert_called_once()


def test_try_str_to_query_type_falls_back_on_empty_string(mocker):
    """Test that try_str_to_query_type falls back to MULTI for empty string."""
    mock_logger = mocker.MagicMock()
    result = try_str_to_query_type("", mock_logger)
    assert result == QueryType.MULTI
