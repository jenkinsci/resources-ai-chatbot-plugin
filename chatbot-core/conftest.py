"""Top-level conftest for the entire test suite."""

import atexit
import os
import shutil
import tempfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# api.services.sessionmanager reads SESSION_FILE_PATH once at import time
# and creates the directory immediately. It is imported transitively when
# the test plugins below import the API router, so default the variable
# to a temporary directory here, before those plugins are loaded. Without
# this, any test that does not redirect the session directory writes
# session files into the real data/sessions directory. An explicitly set
# SESSION_FILE_PATH is respected.
if "SESSION_FILE_PATH" not in os.environ:
    _TEST_SESSION_DIRECTORY = tempfile.mkdtemp(prefix="chatbot-test-sessions-")
    os.environ["SESSION_FILE_PATH"] = _TEST_SESSION_DIRECTORY
    atexit.register(shutil.rmtree, _TEST_SESSION_DIRECTORY, ignore_errors=True)

# Combine the plugins from both unit and integration tests
pytest_plugins = [
    "tests.unit.mocks.test_env",
    "tests.integration.mocks"
]


@pytest.fixture
def client(fastapi_app: FastAPI):
    """Fixture to provide a TestClient for the FastAPI app."""
    return TestClient(fastapi_app)
