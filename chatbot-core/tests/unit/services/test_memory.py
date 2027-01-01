"""Unit tests for in-memory chat session management logic."""

import time
import uuid
from datetime import datetime, timedelta

import pytest

from api.prompts.prompt_builder import build_prompt
from api.services import memory
from api.services.cancellation import is_cancelled


@pytest.fixture(autouse=True)
def reset_memory_sessions():
    """Executed before any test to reset the _sessions across the tests."""
    memory.reset_sessions()

def test_init_session_creates_new_session():
    """Test that a new session is initialized with a valid UUID and is stored."""
    session_id = memory.init_session()

    assert isinstance(session_id, str)
    assert uuid.UUID(session_id)
    assert memory.session_exists(session_id)

def test_get_session_returns_existing_session():
    """Test that get_session retrieves the correct memory object for a valid session."""
    session_id = memory.init_session()
    session = memory.get_session(session_id)

    assert isinstance(session, memory.ChatMemory)
    assert session is memory.get_session(session_id)


def test_get_session_restores_disk_messages_as_langchain_messages(mocker):
    """Test disk-restored sessions keep message object shape used by prompts/routes."""
    session_id = str(uuid.uuid4())
    mocker.patch(
        "api.services.memory.load_session",
        return_value=[
            {"role": "human", "content": "hi"},
            {"role": "ai", "content": "hello"},
        ],
    )

    session = memory.get_session(session_id)

    assert session is not None
    assert [msg.type for msg in session.chat_memory.messages] == ["human", "ai"]
    assert [msg.content for msg in session.chat_memory.messages] == ["hi", "hello"]

    prompt = build_prompt("How are you?", "context", session)
    assert "User: hi" in prompt
    assert "Jenkins Assistant: hello" in prompt


def test_get_session_returns_none_for_invalid_id():
    """Test that get_session returns None when the session ID does not exist."""
    assert memory.get_session("missing-session-id") is None

def test_delete_session_removes_existing_session():
    """Test that delete_session successfully removes an existing session."""
    session_id = memory.init_session()
    deleted = memory.delete_session(session_id)

    assert deleted is True
    assert memory.get_session(session_id) is None
    assert memory.session_exists(session_id) is False

def test_delete_session_returns_false_if_not_exists():
    """Test that delete_session returns False when session does not exist."""
    deleted = memory.delete_session("missing-session-id")

    assert deleted is False


def test_delete_session_removes_persisted_disk_only_session(mocker):
    """Test deleting a session that exists only on disk returns True and removes file."""
    session_id = str(uuid.uuid4())
    mocker.patch("api.services.memory.session_exists_in_json", return_value=True)
    mocked_delete_session_file = mocker.patch(
        "api.services.memory.delete_session_file",
        return_value=True,
    )

    deleted = memory.delete_session(session_id)

    assert deleted is True
    mocked_delete_session_file.assert_called_once_with(session_id)

def test_session_exists_returns_true_for_existing_session():
    """Test that session_exists returns True for a valid, initialized session."""
    session_id = memory.init_session()

    assert memory.session_exists(session_id)

def test_session_exists_returns_false_for_missing_session():
    """Test that session_exists returns False when session is not present."""
    assert not memory.session_exists("missing-session-id")


# Tests for session cleanup (TTL mechanism) - Issue #63


def test_init_session_creates_session_with_timestamp():
    """Test that new sessions are created with last_accessed timestamp."""
    session_id = memory.init_session()

    # Check that session exists and has last_accessed timestamp
    assert memory.session_exists(session_id)
    last_accessed = memory.get_last_accessed(session_id)
    assert last_accessed is not None
    assert isinstance(last_accessed, datetime)


def test_get_session_updates_timestamp():
    """Test that accessing a session updates its last_accessed timestamp."""
    session_id = memory.init_session()
    initial_timestamp = memory.get_last_accessed(session_id)

    # Wait a bit to ensure timestamp difference
    time.sleep(0.1)

    # Access the session
    retrieved_memory = memory.get_session(session_id)
    updated_timestamp = memory.get_last_accessed(session_id)

    assert retrieved_memory is not None
    assert updated_timestamp > initial_timestamp


def test_cleanup_expired_sessions_removes_old_sessions():
    """Test that cleanup_expired_sessions removes sessions older than timeout."""
    # Create test sessions
    session1 = memory.init_session()
    session2 = memory.init_session()
    session3 = memory.init_session()

    # Manually set session1 and session2 to be expired (>24 hours old)
    old_timestamp = datetime.now() - timedelta(hours=25)
    memory.set_last_accessed(session1, old_timestamp)
    memory.set_last_accessed(session2, old_timestamp)

    # session3 remains fresh
    assert memory.get_session_count() == 3

    # Run cleanup
    cleaned_count = memory.cleanup_expired_sessions()

    # Verify results
    assert cleaned_count == 2
    assert memory.get_session_count() == 1
    assert memory.session_exists(session3)
    assert not memory.session_exists(session1)
    assert not memory.session_exists(session2)


def test_cleanup_expired_sessions_preserves_active_sessions():
    """Test that cleanup preserves sessions within the timeout period."""
    # Create sessions
    session1 = memory.init_session()
    session2 = memory.init_session()

    # Both sessions are fresh (just created)
    initial_count = memory.get_session_count()

    # Run cleanup
    cleaned_count = memory.cleanup_expired_sessions()

    # No sessions should be cleaned up
    assert cleaned_count == 0
    assert memory.get_session_count() == initial_count
    assert memory.session_exists(session1)
    assert memory.session_exists(session2)


def test_cleanup_expired_sessions_with_no_sessions():
    """Test that cleanup handles empty session dictionary gracefully."""
    memory.reset_sessions()

    # Run cleanup on empty sessions
    cleaned_count = memory.cleanup_expired_sessions()

    assert cleaned_count == 0
    assert memory.get_session_count() == 0


# ---------- Tests for get_last_accessed / set_last_accessed (PR #215 review) ----------


def test_get_last_accessed_returns_none_for_missing_session():
    """get_last_accessed returns None when the session does not exist in memory."""
    assert memory.get_last_accessed("nonexistent-session-id") is None


def test_get_last_accessed_returns_timestamp_for_in_memory_session():
    """get_last_accessed returns a datetime for a session held in memory."""
    session_id = memory.init_session()
    timestamp = memory.get_last_accessed(session_id)

    assert timestamp is not None
    assert isinstance(timestamp, datetime)


def test_set_last_accessed_returns_false_for_missing_session():
    """set_last_accessed returns False when the session does not exist in memory."""
    result = memory.set_last_accessed("nonexistent-session-id", datetime.now())

    assert result is False


def test_set_last_accessed_updates_timestamp_for_in_memory_session():
    """set_last_accessed updates the timestamp and returns True for an in-memory session."""
    session_id = memory.init_session()
    new_ts = datetime(2025, 1, 1, 12, 0, 0)

    result = memory.set_last_accessed(session_id, new_ts)

    assert result is True
    assert memory.get_last_accessed(session_id) == new_ts


def test_track_generation_marks_session_until_all_replies_finish():
    """Test that a session is generating while any of its replies is pending."""
    with memory.track_generation("session-a"):
        with memory.track_generation("session-a"):
            assert memory.is_generating("session-a")
        assert memory.is_generating("session-a")
        assert not memory.is_generating("session-b")

    assert not memory.is_generating("session-a")


def test_track_generation_is_cleared_after_an_error():
    """Test that a failed reply does not leave the session as generating."""
    with pytest.raises(RuntimeError):
        with memory.track_generation("session-a"):
            raise RuntimeError("generation failed")

    assert not memory.is_generating("session-a")


def test_cancel_generation_only_cancels_the_replies_of_its_session():
    """Test that every pending reply of the session is cancelled, and no other."""
    with memory.track_generation("session-a"):
        with memory.track_generation("session-a"):
            assert memory.cancel_generation("session-a")
            assert is_cancelled()
        assert is_cancelled()
        with memory.track_generation("session-b"):
            assert not is_cancelled()

    assert not is_cancelled()


def test_cancel_generation_does_not_affect_the_next_reply():
    """Test that cancelling without a pending reply does nothing."""
    assert not memory.cancel_generation("session-a")

    with memory.track_generation("session-a"):
        assert not is_cancelled()


def test_delete_session_cancels_its_pending_reply():
    """Test that the model does not keep working for a deleted session."""
    session_id = memory.init_session()

    with memory.track_generation(session_id):
        assert memory.delete_session(session_id)
        assert is_cancelled()
