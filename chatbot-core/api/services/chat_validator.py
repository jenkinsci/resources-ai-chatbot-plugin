"""Validation of raw chat messages received over the WebSocket endpoint."""

import json
from typing import Optional

from pydantic import ValidationError

from api.models.schemas import ChatRequest


class ChatMessageError(ValueError):
    """Raised when a WebSocket chat message is invalid; its text is safe to send to the client."""


def parse_websocket_message(raw: str) -> Optional[ChatRequest]:
    """Validate a raw WebSocket payload, returning None for an empty message to skip."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ChatMessageError("Invalid JSON format.") from exc

    if not isinstance(data, dict):
        raise ChatMessageError("Invalid message payload. Expected JSON object.")

    message = data.get("message", "")
    if message is None or message == "":
        return None

    provider = data.get("provider", "local")
    if not isinstance(provider, str):
        raise ChatMessageError("Provider ID must be a string.")

    try:
        return ChatRequest(message=message, provider=provider)
    except ValidationError as exc:
        raise ChatMessageError("Invalid message. Expected a non-empty string.") from exc
