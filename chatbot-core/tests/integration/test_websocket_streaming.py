"""Integration tests for WebSocket stream tickets and session isolation (Issue #167 / Epic #78)."""

from unittest.mock import patch
import pytest

from api.services import memory


@pytest.fixture(autouse=True)
def reset_memory_sessions():
    """Reset in-memory sessions and stream tickets before every test."""
    memory.reset_sessions()


async def _mock_token_stream(session_id: str, user_message: str):
    """Async generator yielding deterministic tokens for WebSocket streaming tests."""
    del session_id
    for token in ["Hello ", "from ", user_message]:
        yield token


def test_authenticated_websocket_streaming(client):
    """Authenticated user obtains a stream ticket and streams tokens on their own session."""
    create_resp = client.post("/sessions", json={"user_id": "alice"})
    assert create_resp.status_code == 201
    session_id = create_resp.json()["session_id"]

    ticket_resp = client.post(
        f"/sessions/{session_id}/stream-ticket",
        json={"user_id": "alice"},
    )
    assert ticket_resp.status_code == 200
    ticket_data = ticket_resp.json()
    assert ticket_data["ticket"]
    assert ticket_data["expires_in"] == memory.STREAM_TICKET_TTL_SECONDS

    with patch("api.routes.chatbot.get_chatbot_reply_stream", side_effect=_mock_token_stream):
        with client.websocket_connect(
            f"/sessions/{session_id}/stream?ticket={ticket_data['ticket']}"
        ) as ws:
            ws.send_json({"message": "Jenkins"})
            tokens = []
            while True:
                msg = ws.receive_json()
                if msg.get("end"):
                    break
                tokens.append(msg["token"])

    assert "".join(tokens) == "Hello from Jenkins"


def test_anonymous_websocket_streaming(client):
    """Anonymous user creates an anonymous session, obtains a ticket, and streams tokens."""
    create_resp = client.post("/sessions", json={})
    assert create_resp.status_code == 201
    session_data = create_resp.json()
    session_id = session_data["session_id"]
    assert session_data["user_id"].startswith("anonymous:")

    ticket_resp = client.post(
        f"/sessions/{session_id}/stream-ticket",
        json={},
    )
    assert ticket_resp.status_code == 200
    ticket = ticket_resp.json()["ticket"]

    with patch("api.routes.chatbot.get_chatbot_reply_stream", side_effect=_mock_token_stream):
        with client.websocket_connect(
            f"/sessions/{session_id}/stream?ticket={ticket}"
        ) as ws:
            ws.send_json({"message": "World"})
            tokens = []
            while True:
                msg = ws.receive_json()
                if msg.get("end"):
                    break
                tokens.append(msg["token"])

    assert "".join(tokens) == "Hello from World"


def test_cross_user_stream_ticket_rejected(client):
    """Another authenticated user or anonymous user cannot mint a ticket for alice's session."""
    create_resp = client.post("/sessions", json={"user_id": "alice"})
    alice_session = create_resp.json()["session_id"]

    # Another authenticated user (bob) must be rejected with 403
    bob_resp = client.post(
        f"/sessions/{alice_session}/stream-ticket",
        json={"user_id": "bob"},
    )
    assert bob_resp.status_code == 403

    # Anonymous user must also be rejected with 403 on an authenticated user's session
    anon_resp = client.post(
        f"/sessions/{alice_session}/stream-ticket",
        json={},
    )
    assert anon_resp.status_code == 403


def test_websocket_rejects_cross_session_ticket(client):
    """A valid ticket minted for bob's session cannot be used to stream alice's session."""
    alice_session = client.post("/sessions", json={"user_id": "alice"}).json()["session_id"]
    bob_session = client.post("/sessions", json={"user_id": "bob"}).json()["session_id"]

    bob_ticket = client.post(
        f"/sessions/{bob_session}/stream-ticket",
        json={"user_id": "bob"},
    ).json()["ticket"]

    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?ticket={bob_ticket}"
    ) as ws:
        msg = ws.receive_json()
        assert "Unauthorized" in msg["error"]


def test_websocket_rejects_missing_ticket_and_ignores_spoofed_user_id(client):
    """WebSocket must reject connections without a ticket, even if user_id is supplied."""
    alice_session = client.post("/sessions", json={"user_id": "alice"}).json()["session_id"]

    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?user_id=alice"
    ) as ws:
        msg = ws.receive_json()
        assert "Missing stream ticket" in msg["error"]


def test_websocket_ticket_is_single_use_and_expires(client):
    """Tickets cannot be reused after first connection and expired tickets are rejected."""
    alice_session = client.post("/sessions", json={"user_id": "alice"}).json()["session_id"]
    ticket = client.post(
        f"/sessions/{alice_session}/stream-ticket",
        json={"user_id": "alice"},
    ).json()["ticket"]

    # First connection consumes the ticket
    with patch("api.routes.chatbot.get_chatbot_reply_stream", side_effect=_mock_token_stream):
        with client.websocket_connect(
            f"/sessions/{alice_session}/stream?ticket={ticket}"
        ) as ws:
            ws.send_json({"message": "once"})
            while not ws.receive_json().get("end"):
                pass

    # Second connection reusing the same ticket must be rejected
    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?ticket={ticket}"
    ) as ws:
        msg = ws.receive_json()
        assert "Invalid or expired stream ticket" in msg["error"]

    # Expired ticket must be rejected
    expired_ticket = memory.create_stream_ticket(alice_session, "alice", ttl_seconds=-1)
    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?ticket={expired_ticket}"
    ) as ws:
        msg = ws.receive_json()
        assert "Invalid or expired stream ticket" in msg["error"]


def test_stream_ticket_nonexistent_session_returns_404(client):
    """Requesting a stream ticket for a nonexistent session returns 404."""
    resp = client.post(
        "/sessions/nonexistent-session/stream-ticket",
        json={"user_id": "alice"},
    )
    assert resp.status_code == 404
