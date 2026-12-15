"""
Handles in-memory chat session state (conversation memory).
Provides utility functions for session lifecycle.
"""
import asyncio
import secrets
import time
import uuid
from datetime import datetime, timedelta
from threading import Lock
from typing import List, Optional
from langchain.memory import ConversationBufferMemory
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from api.config.loader import CONFIG
from api.services.sessionmanager import (
    delete_session_file,
    load_session,
    session_exists_in_json,
    append_message,
    save_session_metadata,
    load_session_metadata,
    get_persisted_session_ids,
)
# sessionId --> {"memory": ConversationBufferMemory, "last_accessed": datetime, "user_id": str}
# user_id --> Set[session_id]


_sessions = {}
_user_sessions = {}  # Track which sessions belong to which users
_stream_tickets = {}  # ticket -> {"session_id": str, "user_id": str, "expires_at": float}
_lock = Lock()
_ROLE_TO_MESSAGE_CLASS = {
    "human": HumanMessage,
    "user": HumanMessage,
    "ai": AIMessage,
    "assistant": AIMessage,
    "system": SystemMessage,
}

STREAM_TICKET_TTL_SECONDS = 30


def init_session(user_id: str = None) -> str:
    """
    Initialize a new chat session and store its memory object.

    Args:
        user_id (str): The Jenkins user ID. Defaults to None for anonymous access.

    Returns:
        str: A newly generated UUID representing the session ID.
    """
    session_id = str(uuid.uuid4())

    # Use unique anonymous identifier if no user_id provided
    if not user_id:
        user_id = f"anonymous:{session_id}"

    with _lock:
        _sessions[session_id] = {
            "memory": ConversationBufferMemory(return_messages=True),
            "last_accessed": datetime.now(),
            "user_id": user_id
        }

        # Track user-session relationship
        if user_id not in _user_sessions:
            _user_sessions[user_id] = set()
        _user_sessions[user_id].add(session_id)

    # Persist user metadata to disk
    save_session_metadata(session_id, user_id)

    return session_id


def _restore_persisted_message(memory: ConversationBufferMemory, message: object) -> None:
    """
    Restore one persisted message into LangChain memory.

    Persisted snapshots are dicts with {"role": ..., "content": ...}.
    We convert them back to message objects so downstream code can safely
    rely on attributes like msg.type and msg.content.
    """
    if not isinstance(message, dict):
        return

    role = message.get("role", "human")
    normalized_role = role.lower() if isinstance(role, str) else "human"

    content = message.get("content", "")
    if content is None:
        content = ""
    elif not isinstance(content, str):
        content = str(content)

    message_class = _ROLE_TO_MESSAGE_CLASS.get(normalized_role, HumanMessage)
    memory.chat_memory.add_message(message_class(content=content))


def get_session(session_id: str) -> Optional[ConversationBufferMemory]:
    """
    Retrieve the chat session memory for the given session ID.
    Lazily restores from disk if missing in memory.

    Args:
        session_id (str): The session identifier.

    Returns:
        Optional[ConversationBufferMemory]: The memory object if found, else None.
    """

    with _lock:

        session_data = _sessions.get(session_id)

        if session_data:
            session_data["last_accessed"] = datetime.now()
            return session_data["memory"]

        history = load_session(session_id)
        if not history:
            return None

        # Load user_id from metadata
        metadata = load_session_metadata(session_id)
        user_id = metadata.get(
            "user_id", "anonymous") if metadata else "anonymous"

        memory = ConversationBufferMemory(return_messages=True)
        for msg in history:
            _restore_persisted_message(memory, msg)

        _sessions[session_id] = {
            "memory": memory,
            "last_accessed": datetime.now(),
            "user_id": user_id
        }

        # Restore user-session mapping
        if user_id not in _user_sessions:
            _user_sessions[user_id] = set()
        _user_sessions[user_id].add(session_id)

        return memory

async def get_session_async(session_id: str) -> Optional[ConversationBufferMemory]:
    """
    Async wrapper for get_session to prevent event loop blocking.
    """
    return await asyncio.to_thread(get_session, session_id)


def persist_session(session_id: str) -> None:
    """
    Persist the current session messages to disk.

    Args:
        session_id (str): The session identifier.
    """
    session_data = get_session(session_id)
    if session_data:
        messages = [
            {"role": msg.type, "content": msg.content}
            for msg in session_data.chat_memory.messages
        ]
        append_message(session_id, messages)


def delete_session(session_id: str) -> bool:
    """
    Delete a chat session and its persisted data.

    Args:
    session_id (str): The session identifier.

    Returns:
        bool: True if the session existed and was deleted, False otherwise.
    """
    with _lock:
        if session_id is None:
            return True

        session_data = _sessions.get(session_id)
        user_id = session_data.get(
            "user_id", "anonymous") if session_data else None

        in_memory_deleted = _sessions.pop(session_id, None) is not None

        # Remove from user-session mapping
        if user_id and user_id in _user_sessions:
            _user_sessions[user_id].discard(session_id)
            # Clean up empty user entries
            if not _user_sessions[user_id]:
                del _user_sessions[user_id]

        # Invalidate any pending stream tickets for the deleted session
        stale_tickets = [
            t for t, data in _stream_tickets.items()
            if data["session_id"] == session_id
        ]
        for t in stale_tickets:
            _stream_tickets.pop(t, None)

    if in_memory_deleted:
        delete_session_file(session_id)

    return in_memory_deleted


def session_exists(session_id: str) -> bool:
    """
    Check if a chat session exists in memory.

    Args:
    session_id (str): The session identifier.

    Returns:
        bool: True if the session exists, False otherwise.
    """
    with _lock:
        return session_id in _sessions


def reset_sessions():
    """Helper function to clear all sessions and stream tickets. Useful for testing."""
    with _lock:
        _sessions.clear()
        _user_sessions.clear()
        _stream_tickets.clear()


def reset_stream_tickets():
    """Helper function to clear all stream tickets. Useful for testing."""
    with _lock:
        _stream_tickets.clear()



def reload_persisted_sessions() -> int:
    """
    Load all persisted sessions from disk into memory.
    Called once at application startup so that session_exists()
    can remain a fast, memory-only check.

    Returns:
        int: The number of sessions restored.
    """
    session_ids = get_persisted_session_ids()
    loaded = 0
    for session_id in session_ids:
        if get_session(session_id) is not None:
            loaded += 1
    return loaded


def get_last_accessed(session_id: str) -> Optional[datetime]:
    """
    Get the last accessed timestamp for a given session.

    Only returns a timestamp for sessions currently held in memory.
    Disk-persisted sessions do not store a last_accessed timestamp,
    so None is returned for those.

    Args:
        session_id (str): The session identifier.

    Returns:
        Optional[datetime]: The last accessed timestamp if session exists
                            in memory, else None.
    """
    with _lock:
        session_data = _sessions.get(session_id)
        if session_data is not None:
            return session_data["last_accessed"]
    return None


def set_last_accessed(session_id: str, timestamp: datetime) -> bool:
    """
    Set the last accessed timestamp for a given session (for testing purposes).

    Only works for sessions currently held in memory. Disk-persisted
    sessions do not store a last_accessed timestamp.

    Args:
        session_id (str): The session identifier.
        timestamp (datetime): The timestamp to set.

    Returns:
        bool: True if session exists in memory and timestamp was set,
              False otherwise.
    """
    with _lock:
        session_data = _sessions.get(session_id)
        if not session_data:
            return False
        session_data["last_accessed"] = timestamp
        return True

def get_session_count() -> int:
    """
    Get the total number of active sessions (for testing purposes).

    Returns:
        int: The number of active sessions.
    """
    with _lock:
        return len(_sessions)


def cleanup_expired_sessions() -> int:
    """
    Remove sessions that have not been accessed within the configured timeout period.

    Returns:
        int: The number of sessions that were cleaned up.
    """
    timeout_hours = CONFIG.get("session", {}).get("timeout_hours", 24)
    now = datetime.now()
    cutoff_time = now - timedelta(hours=timeout_hours)

    with _lock:
        expired_session_ids = [
            session_id
            for session_id, session_data in _sessions.items()
            if session_data["last_accessed"] < cutoff_time
        ]

        for session_id in expired_session_ids:
            session_data = _sessions.get(session_id)
            user_id = session_data.get(
                "user_id", "anonymous") if session_data else None

            in_memory_deleted = _sessions.pop(session_id, None) is not None

            # Remove from user-session mapping
            if user_id and user_id in _user_sessions:
                _user_sessions[user_id].discard(session_id)
                if not _user_sessions[user_id]:
                    del _user_sessions[user_id]

            if in_memory_deleted and session_exists_in_json(session_id):
                delete_session_file(session_id)

    return len(expired_session_ids)


def get_user_sessions(user_id: str) -> List[str]:
    """
    Retrieve all session IDs for a given user.

    Args:
        user_id (str): The Jenkins user ID.

    Returns:
        List[str]: List of session IDs belonging to the user.
    """
    with _lock:
        return list(_user_sessions.get(user_id, set()))


def validate_session_owner(session_id: str, user_id: str) -> bool:
    """
    Validate that a session belongs to a specific user.

    Args:
        session_id (str): The session identifier.
        user_id (str): The Jenkins user ID.

    Returns:
        bool: True if the session belongs to the user, False otherwise.
    """
    # If no user_id provided (anonymous access), allow access
    # Session isolation is handled via unique anonymous tokens
    if not user_id:
        return True

    with _lock:
        # Check in-memory mapping first
        if user_id in _user_sessions and session_id in _user_sessions[user_id]:
            return True

        # Check if session exists and load its metadata
        session_data = _sessions.get(session_id)
        if session_data:
            return session_data.get("user_id") == user_id

        # Load from disk if not in memory
        metadata = load_session_metadata(session_id)
        if metadata:
            stored_user_id = metadata.get("user_id")
            # For sessions with no stored user_id, deny access to authenticated users
            if not stored_user_id:
                return False
            return stored_user_id == user_id

        return False



def get_session_user_id(session_id: str) -> str | None:
    """
    Get the user_id associated with a session.

    Args:
        session_id (str): The session identifier.

    Returns:
        str | None: The user_id if session exists, else None.
    """
    with _lock:
        session_data = _sessions.get(session_id)
        if session_data:
            return session_data.get("user_id")

        # Load from disk if not in memory
        metadata = load_session_metadata(session_id)
        if metadata:
            return metadata.get("user_id", "anonymous")

        return None


def validate_session_access(session_id: str, user_id: Optional[str]) -> bool:
    """
    Strictly validate whether a caller (authenticated or anonymous) may access a session.

    Unlike legacy validate_session_owner, this enforces Epic #78 isolation for BOTH
    authenticated and anonymous callers:
    - Authenticated caller (user_id provided): allowed only if session owner == user_id.
    - Anonymous caller (user_id is None/empty): allowed only if session is an anonymous
      session (owner == f"anonymous:{session_id}"), never an authenticated user's session.

    Args:
        session_id (str): The session identifier.
        user_id (Optional[str]): Verified Jenkins user ID, or None for anonymous callers.

    Returns:
        bool: True if access is authorized, False otherwise.
    """
    stored_user_id = get_session_user_id(session_id)
    if not stored_user_id:
        return False

    if user_id:
        return stored_user_id == user_id

    return stored_user_id == f"anonymous:{session_id}"


def _prune_expired_tickets_locked(now: float) -> None:
    """Remove expired stream tickets. Must be called while holding _lock."""
    expired = [
        ticket
        for ticket, data in _stream_tickets.items()
        if data["expires_at"] <= now
    ]
    for ticket in expired:
        _stream_tickets.pop(ticket, None)


def create_stream_ticket(
    session_id: str,
    user_id: str,
    ttl_seconds: float = STREAM_TICKET_TTL_SECONDS,
) -> str:
    """
    Create a short-lived, single-use WebSocket stream ticket bound to (session_id, user_id).

    Args:
        session_id (str): The session identifier the ticket authorizes.
        user_id (str): The verified session owner (Jenkins user ID or anonymous:<session_id>).
        ttl_seconds (float): Ticket lifetime in seconds.

    Returns:
        str: Cryptographically random URL-safe ticket string.
    """
    now = time.monotonic()
    ticket = secrets.token_urlsafe(32)
    with _lock:
        _prune_expired_tickets_locked(now)
        _stream_tickets[ticket] = {
            "session_id": session_id,
            "user_id": user_id,
            "expires_at": now + ttl_seconds,
        }
    return ticket


def consume_stream_ticket(ticket: str, session_id: str) -> Optional[str]:
    """
    Validate and atomically consume a single-use WebSocket stream ticket.

    The ticket is always removed on the first consumption attempt (even if expired
    or bound to a different session) to prevent replay or probing.

    Args:
        ticket (str): The ticket presented on the WebSocket URL.
        session_id (str): The session ID from the WebSocket path.

    Returns:
        Optional[str]: The verified session owner user_id if valid, else None.
    """
    if not ticket:
        return None

    now = time.monotonic()
    with _lock:
        _prune_expired_tickets_locked(now)
        ticket_data = _stream_tickets.pop(ticket, None)

    if not ticket_data:
        return None

    if ticket_data["expires_at"] <= now:
        return None

    if ticket_data["session_id"] != session_id:
        return None

    return ticket_data["user_id"]
