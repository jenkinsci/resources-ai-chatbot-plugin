"""Fixtures for integration tests."""

import pytest

from api.services import sessionmanager


@pytest.fixture(autouse=True)
def isolated_session_directory(tmp_path, monkeypatch):
    """Write session files to a per-test temporary directory.

    api.services.sessionmanager captures its session directory at import
    time, so setting SESSION_FILE_PATH inside a fixture is too late on
    its own. Patch the module attribute directly: the helpers imported
    by api.services.memory read it from the sessionmanager module at
    call time. The env var is set as well so any reimport during the
    test picks the same directory. This keeps integration tests from
    writing into, or restoring sessions from, the real data/sessions
    directory.
    """
    session_directory = tmp_path / "sessions"
    session_directory.mkdir()
    monkeypatch.setenv("SESSION_FILE_PATH", str(session_directory))
    monkeypatch.setattr(sessionmanager, "_SESSION_DIRECTORY", str(session_directory))
