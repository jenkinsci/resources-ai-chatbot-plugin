"""Unit Tests for FastAPI routes."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocketDisconnect

from api.routes.chatbot import chatbot_stream
from api.config.providers import ProviderDefinition
from api.services.file_service import FileProcessingError

def test_start_chat(client, mock_init_session):
    """Testing that creating a session returns session ID and location."""
    mock_init_session.return_value = "test-session-id"

    response = client.post("/sessions")

    assert response.status_code == 201
    assert response.json() == {"session_id": "test-session-id"}
    assert response.headers["location"] == "/sessions/test-session-id/message"


def test_get_providers_returns_safe_catalog_metadata(client, mocker):
    """Provider metadata includes configuration status without API keys."""
    mocker.patch(
        "api.routes.chatbot.load_provider_catalog",
        return_value=(
            ProviderDefinition(
                id="local",
                label="Test Local",
                model="test-local",
            ),
            ProviderDefinition(
                id="test_hosted",
                label="Test Hosted",
                model="test/hosted-model",
            ),
        ),
    )
    mocker.patch.dict(
        "os.environ", {"TEST_HOSTED_API_KEY": "test-key"}, clear=False
    )

    response = client.get("/providers")

    assert response.status_code == 200
    assert response.json() == {
        "providers": [
            {
                "id": "local",
                "label": "Test Local",
                "model": "test-local",
                "configured": True,
            },
            {
                "id": "test_hosted",
                "label": "Test Hosted",
                "model": "test/hosted-model",
                "configured": True,
            },
        ]
    }
    assert "test-key" not in response.text


def test_chatbot_reply_success(client, mock_session_exists, mock_get_chatbot_reply):
    """Testing that sending a valid message in a valid session returns a response."""
    mock_session_exists.return_value = True
    mock_get_chatbot_reply.return_value = {"reply": "This is a valid response"}
    data = {"message": "This is a valid query"}

    response = client.post("/sessions/test-session-id/message", json=data)

    assert response.status_code == 200
    assert response.json() == {"reply": "This is a valid response"}


def test_chatbot_reply_activates_selected_provider(
    client, mock_session_exists, mock_get_chatbot_reply, mocker
):
    """Normal requests activate the provider selected in the JSON payload."""
    mock_session_exists.return_value = True
    mock_get_chatbot_reply.return_value = {"reply": "hosted response"}
    selected_provider = object()
    resolve = mocker.patch(
        "api.routes.chatbot.provider_manager.resolve",
        return_value=selected_provider,
    )
    activate = mocker.patch(
        "api.routes.chatbot.provider_manager.activate_provider"
    )

    response = client.post(
        "/sessions/test-session-id/message",
        json={"message": "Hello", "provider": "groq"},
    )

    assert response.status_code == 200
    resolve.assert_called_once_with("groq")
    activate.assert_called_once_with(selected_provider)
    activate.return_value.__exit__.assert_called_once()


def test_chatbot_reply_rejects_unknown_provider(
    client, mock_session_exists, mock_get_chatbot_reply
):
    """Unknown providers return an error instead of falling back locally."""
    mock_session_exists.return_value = True

    response = client.post(
        "/sessions/test-session-id/message",
        json={"message": "Hello", "provider": "unknown"},
    )

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Unsupported LLM provider: unknown"
    }
    mock_get_chatbot_reply.assert_not_called()


def test_log_preview_extracts_and_sanitizes_console_output(client):
    """Preview endpoint returns relevant output with secrets redacted."""
    response = client.post(
        "/log-preview",
        json={
            "log_text": "PASSWORD=raw-secret\n[ERROR] deployment failed",
        },
    )

    assert response.status_code == 200
    assert "PASSWORD=[REDACTED]" in response.json()["preview"]
    assert "[ERROR] deployment failed" in response.json()["preview"]


def test_file_processing_error_hides_internal_details(
    client, mock_session_exists, mocker
):
    """File-processing failures return a safe client-facing message."""
    mock_session_exists.return_value = True
    mocker.patch(
        "api.routes.chatbot.process_uploaded_file",
        side_effect=FileProcessingError("internal parser detail"),
    )

    response = client.post(
        "/sessions/test-session-id/message/upload",
        data={"message": "Analyze this file"},
        files={"files": ("build.log", b"build output", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Unable to process uploaded file."}
    assert "internal parser detail" not in response.text


def test_unexpected_file_error_hides_exception_type(
    client, mock_session_exists, mocker
):
    """Unexpected file failures return a safe client-facing message."""
    mock_session_exists.return_value = True
    mocker.patch(
        "api.routes.chatbot.process_uploaded_file",
        side_effect=RuntimeError("unexpected parser detail"),
    )

    response = client.post(
        "/sessions/test-session-id/message/upload",
        data={"message": "Analyze this file"},
        files={"files": ("build.log", b"build output", "text/plain")},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to process uploaded file."}
    assert "RuntimeError" not in response.text
    assert "unexpected parser detail" not in response.text


def test_chatbot_reply_invalid_session(client, mock_session_exists):
    """Testing that sending a message to an invalid session returns 404."""
    mock_session_exists.return_value = False
    data = {"message": "This is a valid query"}

    response = client.post("/sessions/invalid-session-id/message", json=data)

    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found."}


def test_chatbot_reply_empty_message_returns_422(client, mock_session_exists):
    """Testing that if sending an empty message returns 422 validation error."""
    mock_session_exists.return_value = True
    data = {"message": "   "}
    response = client.post("/sessions/test-session-id/message", json=data)

    errors = response.json()["detail"]

    assert response.status_code == 422
    assert "Message cannot be empty." in errors[0]["msg"]


def test_delete_chat_success(client, mock_delete_session):
    """Testing that deleting an existing session returns confirmation."""
    mock_delete_session.return_value = True

    response = client.delete("/sessions/test-session-id")

    assert response.status_code == 200
    assert response.json() == {"message": "Session test-session-id deleted."}


def test_delete_chat_not_found(client, mock_delete_session):
    """Testing that deleting a session that does not exist returns 404."""
    mock_delete_session.return_value = False

    response = client.delete("/sessions/nonexistent-id")

    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found."}


# =========================
# WebSocket Tests
# =========================

def test_websocket_malformed_json_returns_error_and_stays_alive(
    client, mock_session_exists, mock_get_chatbot_reply_stream
):
    """Malformed JSON must return an error message without closing the connection.

    Before fix: a single bad message like 'hello' would propagate to the
    outer except block and terminate the WebSocket connection entirely.
    After fix: the handler catches json.JSONDecodeError, sends an error
    JSON, and continues listening.
    """
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "reply-token"

    mock_get_chatbot_reply_stream.side_effect = fake_stream

    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        # Send malformed JSON
        ws.send_text("not valid json")
        error_response = ws.receive_json()
        assert error_response == {"error": "Invalid JSON format."}

        # Connection is still alive - send a valid message
        ws.send_json({"message": "Hello"})
        token_response = ws.receive_json()
        assert "token" in token_response
        end_response = ws.receive_json()
        assert end_response == {"end": True}


def test_websocket_valid_json_streams_response(
    client, mock_session_exists, mock_get_chatbot_reply_stream
):
    """A valid JSON message must produce streaming tokens followed by end marker."""
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "Hello"
        yield " world"

    mock_get_chatbot_reply_stream.side_effect = fake_stream

    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_json({"message": "What is Jenkins?"})

        token1 = ws.receive_json()
        assert token1 == {"token": "Hello"}
        token2 = ws.receive_json()
        assert token2 == {"token": " world"}
        end = ws.receive_json()
        assert end == {"end": True}


def test_websocket_provider_error_hides_exception_details(
    client, mock_session_exists, mock_get_chatbot_reply_stream, mocker
):
    """Provider failures return a safe error without exception details."""
    mock_session_exists.return_value = True
    mocker.patch(
        "api.routes.chatbot.provider_manager.resolve",
        side_effect=ValueError("provider secret"),
    )
    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_json({"message": "Request"})
        error = ws.receive_json()
        assert error == {"error": "Unable to generate a response."}
        assert "provider secret" not in str(error)
    mock_get_chatbot_reply_stream.assert_not_called()


def test_websocket_activates_selected_provider(
    client, mock_session_exists, mock_get_chatbot_reply_stream, mocker
):
    """WebSocket requests activate the provider selected in the payload."""
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "response"

    mock_get_chatbot_reply_stream.side_effect = fake_stream
    selected = object()
    resolve = mocker.patch(
        "api.routes.chatbot.provider_manager.resolve", return_value=selected
    )
    activate = mocker.patch(
        "api.routes.chatbot.provider_manager.activate_provider"
    )
    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_json({"message": "Hello", "provider": "groq"})
        assert ws.receive_json() == {"token": "response"}
        assert ws.receive_json() == {"end": True}
    resolve.assert_called_once_with("groq")
    activate.assert_called_once_with(selected)
    activate.return_value.__exit__.assert_called_once()


def test_websocket_empty_message_is_skipped(
    client, mock_session_exists, mock_get_chatbot_reply_stream
):
    """An empty message field must be silently skipped without error."""
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "response"

    mock_get_chatbot_reply_stream.side_effect = fake_stream

    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        # Send valid JSON with empty message - should be skipped
        ws.send_json({"message": ""})

        # Send a real message to prove connection is still alive
        ws.send_json({"message": "Real question"})
        token = ws.receive_json()
        assert token == {"token": "response"}
        end = ws.receive_json()
        assert end == {"end": True}


def test_websocket_non_object_json_returns_error_and_stays_alive(
    client, mock_session_exists, mock_get_chatbot_reply_stream
):
    """Non-object JSON payloads should return a validation error and keep socket open."""
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "ok"

    mock_get_chatbot_reply_stream.side_effect = fake_stream

    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_text("[\"not\", \"an\", \"object\"]")
        error_response = ws.receive_json()
        assert error_response == {"error": "Invalid message payload. Expected JSON object."}

        ws.send_json({"message": "Real question"})
        token = ws.receive_json()
        assert token == {"token": "ok"}
        end = ws.receive_json()
        assert end == {"end": True}


def test_websocket_invalid_session_returns_error_and_closes(
    client, mock_session_exists
):
    """Connecting with a non-existent session ID must return error and close."""
    mock_session_exists.return_value = False

    with client.websocket_connect("/sessions/bad-session/stream") as ws:
        error = ws.receive_json()
        assert error == {"error": "Session not found"}


def test_websocket_persist_session_called_after_streaming(
    client, mock_session_exists, mock_get_chatbot_reply_stream, mock_persist_session
):
    """persist_session must be called after a WebSocket streaming exchange completes.

    Before fix: the WebSocket path updated in-memory history but never
    persisted to disk — messages were lost on server restart.
    After fix: asyncio.create_task runs persist_session in the background.
    """
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, _message):
        yield "token"

    mock_get_chatbot_reply_stream.side_effect = fake_stream

    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_json({"message": "Hello"})
        ws.receive_json()  # token
        ws.receive_json()  # end marker

    mock_persist_session.assert_called_with("test-session-id")


@pytest.mark.parametrize("exception_type", [RuntimeError, ValueError])
@pytest.mark.parametrize("partial", [False, True])
def test_websocket_generation_error_stays_alive(
    client,
    mock_session_exists,
    mock_get_chatbot_reply_stream,
    exception_type,
    partial,
):
    """Generation errors leave the WebSocket ready for another message."""
    mock_session_exists.return_value = True

    async def fake_stream(_session_id, message):
        if message == "fail":
            if partial:
                yield "partial-token"
            raise exception_type("Internal generation failure")
        yield "reply-token"

    mock_get_chatbot_reply_stream.side_effect = fake_stream
    with client.websocket_connect("/sessions/test-session-id/stream") as ws:
        ws.send_json({"message": "fail"})
        if partial:
            assert ws.receive_json() == {"token": "partial-token"}
        assert ws.receive_json() == {"error": "Unable to generate a response."}
        ws.send_json({"message": "Hello"})
        assert ws.receive_json() == {"token": "reply-token"}
        assert ws.receive_json() == {"end": True}


def test_websocket_disconnect_during_stream(
    mock_session_exists, mock_get_chatbot_reply_stream, mock_persist_session
):
    """Disconnecting during output closes the generator without persisting."""
    mock_session_exists.return_value = True
    closed = False

    async def fake_stream(_session_id, _message):
        nonlocal closed
        try:
            yield "first-token"
            yield "second-token"
        finally:
            closed = True

    mock_get_chatbot_reply_stream.side_effect = fake_stream
    websocket = AsyncMock()
    websocket.receive_text.side_effect = [
        json.dumps({"message": "Hello"}),
        WebSocketDisconnect(1000),
    ]
    websocket.send_text.side_effect = WebSocketDisconnect(1006)

    async def run():
        await chatbot_stream(websocket, "test-session-id")
        assert closed

    asyncio.run(run())
    websocket.send_text.assert_awaited_once_with(
        json.dumps({"token": "first-token"})
    )
    websocket.receive_text.assert_awaited_once()
    websocket.close.assert_not_awaited()
    mock_persist_session.assert_not_called()


@pytest.mark.parametrize("error_send_fails", [False, True])
def test_websocket_unexpected_error_closes_connection(
    mock_session_exists,
    mock_get_chatbot_reply_stream,
    mock_persist_session,
    error_send_fails,
):
    """Unexpected errors send a safe frame and close the connection."""
    mock_session_exists.return_value = True
    websocket = AsyncMock()
    websocket.receive_text.side_effect = RuntimeError("Unexpected receive failure")
    if error_send_fails:
        websocket.send_text.side_effect = RuntimeError("Unable to send error frame")
    asyncio.run(chatbot_stream(websocket, "test-session-id"))
    websocket.send_text.assert_awaited_once_with(
        json.dumps({"error": "An unexpected error occurred."})
    )
    websocket.close.assert_awaited_once_with(code=1011)
    mock_get_chatbot_reply_stream.assert_not_called()
    mock_persist_session.assert_not_called()
