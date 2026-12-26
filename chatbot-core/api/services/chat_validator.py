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

    try:
        return ChatRequest.model_validate(data)
    except ValidationError as exc:
        # WebSocket clients may send empty messages that should be skipped.
        if data.get("message") in (None, ""):
            return None

        if any(error["loc"] == ("provider",) for error in exc.errors()):
            raise ChatMessageError("Provider ID must be a string.") from exc

        raise ChatMessageError("Invalid message. Expected a non-empty string.") from exc
