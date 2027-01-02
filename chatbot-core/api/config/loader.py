"""
YAML-based configuration loader.

Loads config.yml into a dictionary and exposes it as CONFIG.
"""

import os
from collections.abc import Mapping

import yaml
from utils import LoggerFactory

logger = LoggerFactory.instance().get_logger("api")

DEFAULT_MAX_MESSAGE_LENGTH = 5000


def load_config():
    """
    Loads and parses the config.yml file located in the same directory.

    Returns:
        dict: Parsed configuration values.
    """
    file_dir = os.path.dirname(__file__)
    config_dev_path = os.path.join(file_dir, "config.yml")
    config_testing_path = os.path.join(file_dir, "config-testing.yml")

    if os.environ.get("PYTEST_VERSION") is not None:
        logger.info("#### Loading test configuration ####")
        config_path = config_testing_path
    else:
        logger.info("#### Loading dev configuration ####")
        config_path = config_dev_path

    with open(config_path, "r", encoding='utf-8') as f:
        config = yaml.safe_load(f)

    return config


CONFIG = load_config()


def get_max_message_length() -> int:
    """Return the maximum allowed chat message length (characters)."""
    chat = CONFIG.get("chat", {})
    if not isinstance(chat, Mapping):
        logger.warning(
            "Expected a mapping for chat. Using the default limit of %d.",
            DEFAULT_MAX_MESSAGE_LENGTH,
        )
        return DEFAULT_MAX_MESSAGE_LENGTH

    limit = chat.get("max_message_length", DEFAULT_MAX_MESSAGE_LENGTH)
    if isinstance(limit, float) and limit.is_integer():
        limit = int(limit)
    if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
        return limit

    logger.warning(
        "Expected a positive integer for chat.max_message_length. Using the default of %d.",
        DEFAULT_MAX_MESSAGE_LENGTH,
    )
    return DEFAULT_MAX_MESSAGE_LENGTH


def get_chunk_settings() -> tuple[int, int]:
    """
    Return the chunk size and chunk overlap (characters) from the config.

    Raises:
        ValueError: If the overlap is bigger than the chunk size.
    """
    chunk_size = CONFIG["chunking"]["chunk_size"]
    chunk_overlap = CONFIG["chunking"]["chunk_overlap"]
    if chunk_overlap > chunk_size:
        raise ValueError(
            f"chunk_overlap ({chunk_overlap}) must not be bigger than "
            f"chunk_size ({chunk_size})"
        )
    return chunk_size, chunk_overlap
