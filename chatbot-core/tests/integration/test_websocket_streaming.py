"""Integration tests for stream tickets and strict session isolation (Issue #167 / Epic #78)."""

from unittest.mock import patch
import pytest

from api.routes.chatbot import JENKINS_USER_ID_HEADER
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
    alice_headers = {JENKINS_USER_ID_HEADER: "alice"}
    create_resp = client.post("/sessions", headers=alice_headers)
    assert create_resp.status_code == 201
    session_id = create_resp.json()["session_id"]

    ticket_resp = client.post(
        f"/sessions/{session_id}/stream-ticket",
        headers=alice_headers,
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
    create_resp = client.post("/sessions")
    assert create_resp.status_code == 201
    session_data = create_resp.json()
    session_id = session_data["session_id"]
    assert session_data["user_id"].startswith("anonymous:")

    ticket_resp = client.post(f"/sessions/{session_id}/stream-ticket")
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
    alice_headers = {JENKINS_USER_ID_HEADER: "alice"}
    bob_headers = {JENKINS_USER_ID_HEADER: "bob"}
    create_resp = client.post("/sessions", headers=alice_headers)
    alice_session = create_resp.json()["session_id"]

    # Another authenticated user (bob) must be rejected with 403
    bob_resp = client.post(
        f"/sessions/{alice_session}/stream-ticket",
        headers=bob_headers,
    )
    assert bob_resp.status_code == 403

    # Anonymous user must also be rejected with 403 on an authenticated user's session
    anon_resp = client.post(f"/sessions/{alice_session}/stream-ticket")
    assert anon_resp.status_code == 403


def test_websocket_rejects_cross_session_ticket(client):
    """A valid ticket minted for bob's session cannot be used to stream alice's session."""
    alice_session = client.post(
        "/sessions", headers={JENKINS_USER_ID_HEADER: "alice"}
    ).json()["session_id"]
    bob_headers = {JENKINS_USER_ID_HEADER: "bob"}
    bob_session = client.post("/sessions", headers=bob_headers).json()["session_id"]

    bob_ticket = client.post(
        f"/sessions/{bob_session}/stream-ticket",
        headers=bob_headers,
    ).json()["ticket"]

    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?ticket={bob_ticket}"
    ) as ws:
        msg = ws.receive_json()
        assert "Unauthorized" in msg["error"]


def test_websocket_rejects_missing_ticket_and_ignores_spoofed_user_id(client):
    """WebSocket must reject connections without a ticket, even if user_id is supplied."""
    alice_session = client.post(
        "/sessions", headers={JENKINS_USER_ID_HEADER: "alice"}
    ).json()["session_id"]

    with client.websocket_connect(
        f"/sessions/{alice_session}/stream?user_id=alice"
    ) as ws:
        msg = ws.receive_json()
        assert "Missing stream ticket" in msg["error"]


def test_websocket_ticket_is_single_use_and_expires(client):
    """Tickets cannot be reused after first connection and expired tickets are rejected."""
    alice_headers = {JENKINS_USER_ID_HEADER: "alice"}
    alice_session = client.post("/sessions", headers=alice_headers).json()["session_id"]
    ticket = client.post(
        f"/sessions/{alice_session}/stream-ticket",
        headers=alice_headers,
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
        headers={JENKINS_USER_ID_HEADER: "alice"},
    )
    assert resp.status_code == 404


def test_anonymous_rejected_on_all_owned_session_endpoints(client):
    """Anonymous caller (no X-Jenkins-User-Id header) is rejected on all owned session routes."""
    alice_session = client.post(
        "/sessions", headers={JENKINS_USER_ID_HEADER: "alice"}
    ).json()["session_id"]

    # History (GET)
    assert client.get(f"/sessions/{alice_session}/message").status_code == 403

    # Reply (POST JSON) - even with spoofed user_id in JSON body
    assert (
        client.post(
            f"/sessions/{alice_session}/message",
            json={"message": "Hello", "user_id": "alice"},
        ).status_code
        == 403
    )

    # Multipart upload (POST multipart) - even with spoofed user_id form field
    assert (
        client.post(
            f"/sessions/{alice_session}/message/upload",
            data={"message": "Analyze", "user_id": "alice"},
            files={"files": ("note.txt", b"hello", "text/plain")},
        ).status_code
        == 403
    )

    # Delete (DELETE) - even with spoofed user_id query parameter
    assert (
        client.delete(f"/sessions/{alice_session}?user_id=alice").status_code
        == 403
    )

    # Stream ticket (POST)
    assert (
        client.post(f"/sessions/{alice_session}/stream-ticket").status_code
        == 403
    )


def test_cross_user_rejected_on_all_session_endpoints(client):
    """Another authenticated user (bob) is rejected on all of alice's session routes."""
    alice_headers = {JENKINS_USER_ID_HEADER: "alice"}
    bob_headers = {JENKINS_USER_ID_HEADER: "bob"}
    alice_session = client.post("/sessions", headers=alice_headers).json()["session_id"]

    # History
    assert (
        client.get(f"/sessions/{alice_session}/message", headers=bob_headers).status_code
        == 403
    )

    # Message
    assert (
        client.post(
            f"/sessions/{alice_session}/message",
            json={"message": "Hello", "user_id": "alice"},
            headers=bob_headers,
        ).status_code
        == 403
    )

    # Multipart upload with spoofed user_id form field
    assert (
        client.post(
            f"/sessions/{alice_session}/message/upload",
            data={"message": "Analyze", "user_id": "alice"},
            files={"files": ("note.txt", b"hello", "text/plain")},
            headers=bob_headers,
        ).status_code
        == 403
    )

    # Delete
    assert (
        client.delete(f"/sessions/{alice_session}", headers=bob_headers).status_code
        == 403
    )

    # Stream ticket
    assert (
        client.post(
            f"/sessions/{alice_session}/stream-ticket", headers=bob_headers
        ).status_code
        == 403
    )


def test_upload_ignores_spoofed_user_id_and_uses_gatekeeper_header(
    client, mock_llm_provider, mock_get_relevant_documents
):
    """Multipart upload authorizes strictly via X-Jenkins-User-Id, ignoring form user_id."""
    mock_llm_provider.generate.return_value = "Uploaded reply"
    mock_get_relevant_documents.return_value = (
        [{"id": "doc1", "chunk_text": "context"}],
        [0.9],
    )

    alice_headers = {JENKINS_USER_ID_HEADER: "alice"}
    bob_headers = {JENKINS_USER_ID_HEADER: "bob"}
    alice_session = client.post("/sessions", headers=alice_headers).json()["session_id"]

    # Bob spoofing user_id=alice in multipart form data must still get 403
    spoof_resp = client.post(
        f"/sessions/{alice_session}/message/upload",
        data={"message": "Analyze", "user_id": "alice"},
        files={"files": ("note.txt", b"hello", "text/plain")},
        headers=bob_headers,
    )
    assert spoof_resp.status_code == 403

    # Alice with valid X-Jenkins-User-Id header succeeds even if form has another user_id
    owner_resp = client.post(
        f"/sessions/{alice_session}/message/upload",
        data={"message": "Analyze", "user_id": "mallory"},
        files={"files": ("note.txt", b"hello", "text/plain")},
        headers=alice_headers,
    )
    assert owner_resp.status_code == 200
    assert owner_resp.json()["reply"] == "Uploaded reply"
