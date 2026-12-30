"""
Handles in-memory chat session state (conversation memory).
Provides utility functions for session lifecycle.
"""
import asyncio
import uuid
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Event, Lock
from typing import Optional
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from api.config.loader import CONFIG
from api.services.cancellation import CURRENT_STOP
from api.services.sessionmanager import(
    delete_session_file,
    load_session,
    session_exists_in_json,
    append_message,
    get_persisted_session_ids
)


class ChatHistory:
    """Ordered list of chat messages for a single session."""
    def __init__(self):
        self.messages: list[BaseMessage] = []

    def add_message(self, message: BaseMessage) -> None:
        """Append a message to the history."""
        self.messages.append(message)

    def add_user_message(self, content: str) -> None:
        """Append a user message to the history."""
        self.add_message(HumanMessage(content=content))

    def add_ai_message(self, content: str) -> None:
        """Append an assistant message to the history."""
        self.add_message(AIMessage(content=content))


class ChatMemory:  # pylint: disable=too-few-public-methods
    """Per-session chat memory (replaces the deprecated ConversationBufferMemory)."""
    def __init__(self):
        self.chat_memory = ChatHistory()

# sessionId --> {"memory": ChatMemory, "last_accessed": datetime}


_sessions = {}
_lock = Lock()
_ROLE_TO_MESSAGE_CLASS = {
    "human": HumanMessage,
    "user": HumanMessage,
    "ai": AIMessage,
    "assistant": AIMessage,
    "system": SystemMessage,
}
# sessionId --> stop events of the replies currently being generated
_generating: defaultdict[str, set[Event]] = defaultdict(set)
# Only guards _generating. Never held together with _lock, so that the two
# cannot deadlock.
_generating_lock = Lock()


def init_session() -> str:
    """
    Initialize a new chat session and store its memory object.

    Returns:
    str: A newly generated UUID representing the session ID.
    """
    session_id = str(uuid.uuid4())
    with _lock:
        _sessions[session_id] = {
            "memory": ChatMemory(),
            "last_accessed": datetime.now()
        }
    return session_id


def _restore_persisted_message(memory: ChatMemory, message: object) -> None:
    """
    Restore one persisted message into the chat memory.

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


def get_session(session_id: str) -> Optional[ChatMemory]:
    """
    Retrieve the chat session memory for the given session ID.
    Lazily restores from disk if missing in memory.

    Args:
        session_id (str): The session identifier.

    Returns:
        Optional[ChatMemory]: The memory object if found, else None.
    """

    with _lock:

        session_data = _sessions.get(session_id)

        if session_data :
            session_data["last_accessed"] = datetime.now()
            return session_data["memory"]

        history = load_session(session_id)
        if not history:
            return None

        memory = ChatMemory()
        for msg in history:
            _restore_persisted_message(memory, msg)

        _sessions[session_id] = {
            "memory": memory,
            "last_accessed": datetime.now()
        }

        return memory

async def get_session_async(session_id: str) -> Optional[ChatMemory]:
    """
    Async wrapper for get_session to prevent event loop blocking.
    """
    return await asyncio.to_thread(get_session, session_id)


def persist_session(session_id: str)-> None:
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
    Delete a chat session and its persisted data, and cancel its pending replies.

    Args:
    session_id (str): The session identifier.

    Returns:
        bool: True if the session existed and was deleted, False otherwise.
    """
    cancel_generation(session_id)
    with _lock:
        if session_id is None:
            return True
        in_memory_deleted = _sessions.pop(session_id, None) is not None

    persisted_deleted = False
    if session_exists_in_json(session_id):
        persisted_deleted = delete_session_file(session_id)

    return in_memory_deleted or persisted_deleted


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


@contextmanager
def track_generation(session_id: str):
    """
    Mark a session as generating a reply for the duration of the block.
    The reply can be stopped with cancel_generation.

    Args:
        session_id (str): The session identifier.
    """
    stop = Event()
    with _generating_lock:
        _generating[session_id].add(stop)
    token = CURRENT_STOP.set(stop)
    try:
        yield
    finally:
        CURRENT_STOP.reset(token)
        with _generating_lock:
            _generating[session_id].discard(stop)
            if not _generating[session_id]:
                del _generating[session_id]


def cancel_generation(session_id: str) -> bool:
    """
    Cancel the replies that are being generated for a session.

    Args:
        session_id (str): The session identifier.

    Returns:
        bool: True if there was a reply to cancel, False otherwise.
    """
    with _generating_lock:
        stops = list(_generating.get(session_id, ()))
    for stop in stops:
        stop.set()
    return bool(stops)


def is_generating(session_id: str) -> bool:
    """
    Check if a reply is currently being generated for a session.

    Args:
        session_id (str): The session identifier.

    Returns:
        bool: True if at least one reply is being generated, False otherwise.
    """
    with _generating_lock:
        return session_id in _generating


def reset_sessions():
    """Helper function to clear all sessions. Useful for testing."""
    with _lock:
        _sessions.clear()
    with _generating_lock:
        _generating.clear()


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
            in_memory_deleted = _sessions.pop(session_id, None) is not None
            if in_memory_deleted and session_exists_in_json(session_id):
                delete_session_file(session_id)

    return len(expired_session_ids)
