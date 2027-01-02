"""Unit tests for the chunk settings used by the chunking scripts."""

import importlib

import pytest
from api.config.loader import CONFIG, get_chunk_settings


@pytest.mark.parametrize("source", ["docs", "plugins", "stack", "discourse"])
def test_script_reads_chunk_settings_from_config(source, monkeypatch):
    """Test that each script uses the config values instead of fixed numbers."""
    module = importlib.import_module(f"data.chunking.extract_chunk_{source}")

    with monkeypatch.context() as patch:
        patch.setitem(CONFIG, "chunking", {"chunk_size": 800, "chunk_overlap": 50})
        importlib.reload(module)
        settings = (module.CHUNK_SIZE, module.CHUNK_OVERLAP)

    # Load the script again with the normal settings for the other tests.
    importlib.reload(module)
    assert settings == (800, 50)


def test_overlap_bigger_than_chunk_size_is_rejected(monkeypatch):
    """Test that a wrong overlap gives a clear error."""
    monkeypatch.setitem(CONFIG, "chunking", {"chunk_size": 100, "chunk_overlap": 500})

    with pytest.raises(ValueError, match="must not be bigger than"):
        get_chunk_settings()
