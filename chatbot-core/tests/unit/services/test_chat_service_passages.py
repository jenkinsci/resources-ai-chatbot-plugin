"""Unit tests for structured passage tracking and session-tagged passage logging."""

import asyncio
import logging
from unittest.mock import MagicMock

from api.models.schemas import ChatResponse
from api.services.chat_service import (
    PromptPassage,
    RetrievedContext,
    get_chatbot_reply,
    get_chatbot_reply_stream,
    retrieve_context_with_passages,
)


def test_retrieve_context_with_passages_keeps_metadata_in_prompt_order(
    mock_get_relevant_documents, mocker
):
    """Retrieval keeps each passage's source, ID, title, and text without changing the prompt."""
    found = {
        "plugins": [
            {
                "id": "id-a",
                "chunk_text": "First",
                "metadata": {
                    "data_source": "jenkins_plugins_documentation",
                    "title": "git",
                },
            },
            {"id": "id-b", "chunk_text": "", "metadata": {"title": "skipped"}},
            {"id": "id-c", "chunk_text": "Second", "metadata": {"title": "mailer"}},
        ],
        "docs": [{"id": "id-d", "chunk_text": "Third", "metadata": {"title": None}}],
    }
    mock_get_relevant_documents.side_effect = lambda *args, source_name, **kwargs: (
        found.get(source_name, []), None
    )
    mocker.patch("api.services.chat_service.build_graph_runtime_context", return_value="")

    retrieved = retrieve_context_with_passages("How do I use git?")

    assert retrieved.context == (
        "[Source: plugins]\n[Plugin: git]\nFirst\n\n"
        "[Source: plugins]\nSecond\n\n"
        "[Source: docs]\nThird"
    )
    assert retrieved.passages == [
        PromptPassage(
            source="plugins",
            passage_id="id-a",
            title="git",
            text="[Plugin: git]\nFirst",
        ),
        PromptPassage(
            source="plugins",
            passage_id="id-c",
            title="mailer",
            text="Second",
        ),
        PromptPassage(
            source="docs",
            passage_id="id-d",
            title="",
            text="Third",
        ),
    ]


def test_get_chatbot_reply_logs_retrieved_passages_with_session_id(
    mock_get_session,
    mock_retrieve_context_with_passages,
    mock_prompt_builder,
    mock_llm_provider,
    caplog,
):
    """Normal chat logs retrieved passages with the session ID without changing reply or prompt."""
    logging.getLogger("API").propagate = True
    mock_get_session.return_value.chat_memory = MagicMock()
    mock_retrieve_context_with_passages.return_value = RetrievedContext(
        context="[Source: plugins]\nSecret passage body",
        passages=[
            PromptPassage(
                source="plugins",
                passage_id="id-a",
                title="git\nplugin",
                text="Secret passage body",
            ),
            PromptPassage(
                source="docs",
                passage_id="id-d",
                title="",
                text="Doc body",
            ),
        ],
    )
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Answer"

    with caplog.at_level(logging.INFO):
        response = get_chatbot_reply("session-42", "How do I use git?")

    assert response == ChatResponse(reply="Answer")
    mock_prompt_builder.assert_called_once_with(
        "How do I use git?",
        "[Source: plugins]\nSecret passage body",
        mock_get_session.return_value,
    )
    assert (
        "Passages retrieved for session 'session-42': "
        "[1] (plugins) id-a git plugin; [2] (docs) id-d"
    ) in caplog.text
    assert "Secret passage body" not in caplog.text


def test_get_chatbot_reply_stream_logs_retrieved_passages_with_session_id(
    mock_retrieve_context_with_passages,
    mock_prompt_builder,
    mock_llm_provider,
    mocker,
    caplog,
):
    """Streaming chat logs retrieved passages with the session ID."""
    logging.getLogger("API").propagate = True
    session = MagicMock(chat_memory=MagicMock())
    mocker.patch(
        "api.services.chat_service.get_session_async",
        new=mocker.AsyncMock(return_value=session),
    )
    mock_retrieve_context_with_passages.return_value = RetrievedContext(
        context="[Source: discourse]\nThread text",
        passages=[
            PromptPassage(
                source="discourse",
                passage_id="id-f",
                title="Pipeline timeout",
                text="Thread text",
            )
        ],
    )
    mock_prompt_builder.return_value = "Built prompt"

    async def fake_stream(**_kwargs):
        yield "Streamed answer"

    mock_llm_provider.generate_stream = fake_stream

    async def collect():
        return [token async for token in get_chatbot_reply_stream("stream-7", "Timeout help")]

    with caplog.at_level(logging.INFO):
        tokens = asyncio.run(collect())

    assert tokens == ["Streamed answer"]
    assert (
        "Passages retrieved for session 'stream-7': "
        "[1] (discourse) id-f Pipeline timeout"
    ) in caplog.text


def test_get_chatbot_reply_skips_passage_log_when_empty(
    mock_get_session,
    mock_retrieve_context_with_passages,
    mock_prompt_builder,
    mock_llm_provider,
    caplog,
):
    """No passage log line is emitted when retrieval returns no passages."""
    logging.getLogger("API").propagate = True
    mock_get_session.return_value.chat_memory = MagicMock()
    mock_retrieve_context_with_passages.return_value = RetrievedContext("No context available.", [])
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Answer"

    with caplog.at_level(logging.INFO):
        get_chatbot_reply("session-empty", "Unknown query")

    assert "Passages retrieved for session" not in caplog.text
