"""Unit tests for the FastAPI lifespan hooks."""

import asyncio
from unittest.mock import MagicMock

import pytest

from api import main
from api.models import llama_cpp_provider


@pytest.fixture(name="quiet_startup")
def quiet_startup_fixture(monkeypatch):
    """Skip the startup work lifespan does before it yields."""
    monkeypatch.setattr(main, "load_provider_catalog", lambda: None)
    monkeypatch.setattr(main, "sync_provider_env", lambda _catalog: None)
    monkeypatch.setattr(main, "reload_persisted_sessions", lambda: 0)
    monkeypatch.setattr(main, "refresh_graph_if_stale", lambda _logger: None)


async def _run_lifespan():
    async with main.lifespan(main.app):
        pass


@pytest.mark.usefixtures("quiet_startup")
def test_shutdown_closes_the_llm_provider(monkeypatch):
    """The local provider is closed once the app shuts down."""
    provider = MagicMock()
    monkeypatch.setattr(llama_cpp_provider, "llm_provider", provider)

    asyncio.run(_run_lifespan())

    provider.close.assert_called_once_with()


@pytest.mark.usefixtures("quiet_startup")
def test_shutdown_without_an_llm_provider_does_not_fail(monkeypatch):
    """Test mode has no provider, and shutdown still completes."""
    monkeypatch.setattr(llama_cpp_provider, "llm_provider", None)

    asyncio.run(_run_lifespan())


@pytest.mark.usefixtures("quiet_startup")
def test_local_streaming_works_after_the_app_is_restarted(monkeypatch):
    """Starting the app again in the same process makes the provider usable again."""
    def fake_llama(**_kwargs):
        return iter([{"choices": [{"text": "token"}]}])

    monkeypatch.setattr(llama_cpp_provider, "LLAMA_CPP_AVAILABLE", True)
    monkeypatch.setattr(llama_cpp_provider, "Llama", lambda **_kwargs: fake_llama)
    provider = llama_cpp_provider.LlamaCppProvider()
    monkeypatch.setattr(llama_cpp_provider, "llm_provider", provider)

    async def run_app_and_stream():
        async with main.lifespan(main.app):
            return [token async for token in provider.generate_stream("p", 10)]

    assert asyncio.run(run_app_and_stream()) == ["token"]
    assert asyncio.run(run_app_and_stream()) == ["token"]
