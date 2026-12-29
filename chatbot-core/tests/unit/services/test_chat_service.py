"""Unit tests for chat service logic."""

import asyncio
import json
import logging
import threading
from types import MappingProxyType
from unittest.mock import MagicMock, create_autospec
import pytest
from api.services import chat_service
from api.services.chat_service import (
    generate_answer,
    get_chatbot_reply,
    get_chatbot_reply_stream,
    retrieve_context,
)
from api.config.loader import CONFIG
from api.tools.tools import TOOL_REGISTRY
from api.tools.utils import get_default_tools_call


from api.models.schemas import ChatResponse, FileAttachment, FileType


def expected_context_for_all_sources(text: str) -> str:
    """Build expected context when each configured source returns the same text."""
    return "\n\n".join(
        f"[Source: {source_name}]\n{text}"
        for source_name in CONFIG["tool_names"].values()
    )


def test_get_chatbot_reply_success(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test response of get_chatbot_reply for a valid chat session."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = "Context to answer"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "LLM answers to the query"

    response = get_chatbot_reply("session-id", "Query for the LLM")

    assert isinstance(response, ChatResponse)
    assert response.reply == "LLM answers to the query"
    mock_chat_memory.add_user_message.assert_called_once_with(
        "Query for the LLM")
    mock_chat_memory.add_ai_message.assert_called_once_with(
        "LLM answers to the query")


def test_get_chatbot_reply_session_not_found(mock_get_session):
    """Testing that RuntimeError is raised if session does not exist."""
    mock_get_session.return_value = None

    with pytest.raises(RuntimeError) as exc_info:
        get_chatbot_reply("missing-session-id", "Query for the LLM")

    assert "Session 'missing-session-id' not found in the memory store." in str(
        exc_info.value)


def test_get_chatbot_reply_does_not_log_raw_content(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    caplog
):
    """Ensure sensitive payloads are not logged at INFO level."""
    logging.getLogger("API").propagate = True

    sensitive_query = "token=abc123"
    sensitive_context = "internal secret context"
    sensitive_prompt = "prompt contains password=top-secret"

    mock_chat_memory = MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory
    mock_retrieve_context.return_value = sensitive_context
    mock_prompt_builder.return_value = sensitive_prompt
    mock_llm_provider.generate.return_value = "safe response"

    with caplog.at_level(logging.INFO):
        get_chatbot_reply("session-id", sensitive_query)

    assert sensitive_query not in caplog.text
    assert sensitive_context not in caplog.text
    assert sensitive_prompt not in caplog.text
    assert "New message from session 'session-id'" in caplog.text


def test_get_chatbot_reply_debug_logs_are_sanitized(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    caplog
):
    """Ensure payload-heavy debug logs keep structure but redact secrets."""
    logging.getLogger("API").propagate = True

    sanitized_query = "api_key=[REDACTED]"
    sanitized_context = "password=[REDACTED]"
    sanitized_prompt = "Authorization: [REDACTED]"

    mock_chat_memory = MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory
    mock_retrieve_context.return_value = "context password=top-secret"
    mock_prompt_builder.return_value = (
        "prompt Authorization: Bearer "
        "ghp_1234567890abcdef1234567890abcdef1234"
    )
    mock_llm_provider.generate.return_value = "safe response"

    with caplog.at_level(logging.DEBUG, logger="API"):
        get_chatbot_reply("session-id", "api_key=abc123")

    assert "api_key=abc123" not in caplog.text
    assert "password=top-secret" not in caplog.text
    assert "ghp_1234567890abcdef1234567890abcdef1234" not in caplog.text
    assert sanitized_query in caplog.text
    assert sanitized_context in caplog.text
    assert sanitized_prompt in caplog.text


def test_generate_answer_error_logs_sanitized_prompt(mock_llm_provider, caplog):
    """Ensure failed prompt logging is sanitized across ERROR and DEBUG paths."""
    logging.getLogger("API").propagate = True
    sensitive_prompt = "api_key=very-secret-key"
    mock_llm_provider.generate.side_effect = RuntimeError("provider failure")

    with caplog.at_level(logging.DEBUG, logger="API"):
        response = generate_answer(sensitive_prompt)

    assert response == "Sorry, I'm having trouble generating a response right now."
    assert sensitive_prompt not in caplog.text
    assert "LLM generation failed" in caplog.text
    assert "api_key=[REDACTED]" in caplog.text


FALLBACK_REPLY = "Sorry, I'm having trouble generating a response right now."


def test_get_chatbot_reply_llm_failure_skips_memory(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider
):
    """On provider failure the fallback is returned but the turn is not saved."""
    mock_chat_memory = MagicMock()
    mock_get_session.return_value.chat_memory = mock_chat_memory
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.side_effect = RuntimeError("provider failure")

    response = get_chatbot_reply("session-id", "Query for the LLM")

    assert response.reply == FALLBACK_REPLY
    mock_chat_memory.add_user_message.assert_not_called()
    mock_chat_memory.add_ai_message.assert_not_called()


def _run_stream(mocker, mock_llm_provider, tokens, error=None):
    """Run get_chatbot_reply_stream against a fake provider stream."""
    mock_chat_memory = MagicMock()
    session = MagicMock(chat_memory=mock_chat_memory)
    mocker.patch(
        "api.services.chat_service.get_session_async",
        new=mocker.AsyncMock(return_value=session))
    mocker.patch("api.services.chat_service.retrieve_context", return_value="Context")
    mocker.patch("api.services.chat_service.build_prompt", return_value="Built prompt")

    async def fake_stream(**_kwargs):
        for token in tokens:
            yield token
        if error is not None:
            raise error

    mock_llm_provider.generate_stream = fake_stream

    async def collect():
        return [token async for token in get_chatbot_reply_stream("session-id", "Query")]

    return asyncio.run(collect()), mock_chat_memory


def test_get_chatbot_reply_stream_saves_successful_reply(mocker, mock_llm_provider):
    """A completed stream saves the full reply to memory."""
    tokens, chat_memory = _run_stream(mocker, mock_llm_provider, ["Hello", " there"])

    assert tokens == ["Hello", " there"]
    chat_memory.add_user_message.assert_called_once_with("Query")
    chat_memory.add_ai_message.assert_called_once_with("Hello there")


def test_get_chatbot_reply_stream_llm_failure_skips_memory(mocker, mock_llm_provider):
    """A stream that fails before any token yields the fallback and saves nothing."""
    tokens, chat_memory = _run_stream(
        mocker, mock_llm_provider, [], RuntimeError("provider failure"))

    assert tokens == [FALLBACK_REPLY]
    chat_memory.add_user_message.assert_not_called()
    chat_memory.add_ai_message.assert_not_called()


def test_get_chatbot_reply_stream_partial_failure_skips_memory(mocker, mock_llm_provider):
    """Partial tokens followed by a failure are streamed but not saved."""
    tokens, chat_memory = _run_stream(
        mocker, mock_llm_provider, ["Partial", " answer"], RuntimeError("dropped"))

    assert tokens == ["Partial", " answer", FALLBACK_REPLY]
    chat_memory.add_user_message.assert_not_called()
    chat_memory.add_ai_message.assert_not_called()


def test_get_chatbot_reply_stream_does_not_block_event_loop(mocker, mock_llm_provider):
    """retrieve_context runs off the event loop so concurrent coroutines keep running."""
    mock_chat_memory = MagicMock()
    session = MagicMock(chat_memory=mock_chat_memory)
    mocker.patch(
        "api.services.chat_service.get_session_async",
        new=mocker.AsyncMock(return_value=session),
    )
    mocker.patch("api.services.chat_service.build_prompt", return_value="Built prompt")

    started = threading.Event()
    allow_finish = threading.Event()
    loop_ran_during_retrieval = False

    def blocking_retrieve_context(_user_input):
        started.set()
        assert allow_finish.wait(timeout=2.0), "event loop was blocked during retrieve_context"
        return "Context"

    mocker.patch(
        "api.services.chat_service.retrieve_context",
        side_effect=blocking_retrieve_context,
    )

    async def fake_stream(**_kwargs):
        yield "ok"

    mock_llm_provider.generate_stream = fake_stream

    async def run_concurrently():
        nonlocal loop_ran_during_retrieval

        async def consume_stream():
            return [token async for token in get_chatbot_reply_stream("session-id", "Query")]

        async def concurrent_task():
            nonlocal loop_ran_during_retrieval
            while not started.is_set():
                await asyncio.sleep(0.01)
            loop_ran_during_retrieval = True
            allow_finish.set()

        tokens, _ = await asyncio.gather(consume_stream(), concurrent_task())
        return tokens

    tokens = asyncio.run(run_concurrently())

    assert loop_ran_during_retrieval is True
    assert tokens == ["ok"]


def test_retrieve_context_with_placeholders(mock_get_relevant_documents):
    """Test retrieve_context replaces placeholders with code blocks correctly."""
    mock_documents = get_mock_documents("with_placeholders")
    mock_get_relevant_documents.return_value = (mock_documents, None)

    result = retrieve_context("This is an interesting query")

    document = mock_documents[0]

    assert document["code_blocks"][0] in result
    assert document["code_blocks"][1] in result
    assert "[[CODE_BLOCK_0]]" not in result
    assert "[[CODE_SNIPPET_1]]" not in result
    expected_text = (
        "Here is a code block: print('Hello, code block'), and here you have "
        "a code snippet: print('Hello, code snippet')"
    )
    assert result == expected_context_for_all_sources(expected_text)


def test_retrieve_context_no_documents(mock_get_relevant_documents):
    """Test retrieve_context returns empty context message when no data is found."""
    mock_get_relevant_documents.return_value = ([], None)

    result = retrieve_context("This is a relevant query")

    assert result == CONFIG["retrieval"]["empty_context_message"]


def test_retrieve_context_missing_id(mock_get_relevant_documents, caplog):
    """Test retrieve_context skips chunks missing an ID and logs a warning."""
    mock_get_relevant_documents.return_value = (
        get_mock_documents("missing_id"), None)
    logging.getLogger("API").propagate = True

    with caplog.at_level(logging.WARNING):
        result = retrieve_context("Query with missing ID")

    assert CONFIG["retrieval"]["empty_context_message"] == result
    assert "Id of retrieved context not found" in caplog.text


def test_retrieve_context_missing_text(mock_get_relevant_documents, caplog):
    """Test retrieve_context skips chunks missing text and logs a warning."""
    mock_get_relevant_documents.return_value = (
        get_mock_documents("missing_text"), None)
    logging.getLogger("API").propagate = True

    with caplog.at_level(logging.WARNING):
        result = retrieve_context("Query with missing text")

    assert CONFIG["retrieval"]["empty_context_message"] == result
    assert "Text of chunk with ID doc-111 (source 'plugins') is missing" in caplog.text


def test_retrieve_context_with_missing_code(mock_get_relevant_documents, caplog):
    """Test retrieve_context replaces unmatched placeholders with [MISSING_CODE]."""
    mock_documents = get_mock_documents("missing_code")
    mock_get_relevant_documents.return_value = (mock_documents, None)
    logging.getLogger("API").propagate = True

    with caplog.at_level(logging.WARNING):
        result = retrieve_context("Query with too many placeholders")

    document = mock_documents[0]

    assert document["code_blocks"][0] in result
    assert "[MISSING_CODE]" in result
    expected_text = "Snippet 1: print('Only one snippet'), Snippet 2: [MISSING_CODE]"
    assert result == expected_context_for_all_sources(expected_text)
    assert "More placeholders than code blocks in chunk with ID doc-111" in caplog.text


def test_retrieve_context_appends_graph_context(
    mock_get_relevant_documents,
    mocker,
):
    """Test retrieve_context appends GraphRAG context when available."""
    mock_get_relevant_documents.return_value = (get_mock_documents("plain"), None)
    graph_context_mock = mocker.patch(
        "api.services.chat_service.build_graph_runtime_context",
        return_value="[Source: plugin_relation_graph]\ngit DEPENDS_ON scm-api",
    )

    result = retrieve_context("What does git depend on?")

    assert "[Source: plugins]\nPlugin documentation text" in result
    assert "[Source: plugin_relation_graph]\ngit DEPENDS_ON scm-api" in result
    graph_context_mock.assert_called_once()


def get_mock_documents(doc_type: str):
    """Helper function to retrieve the mock documents."""
    if doc_type == "with_placeholders":
        return [
            {
                "id": "doc-111",
                "chunk_text": (
                    "Here is a code block: [[CODE_BLOCK_0]], "
                    "and here you have a code snippet: [[CODE_SNIPPET_1]]"
                ),
                "code_blocks": [
                    "print('Hello, code block')",
                    "print('Hello, code snippet')"
                ]
            }
        ]
    if doc_type == "missing_id":
        return [
            {
                "chunk_text": "Some text with placeholder [[CODE_BLOCK_0]]",
                "code_blocks": ["print('orphan block')"]
            }
        ]
    if doc_type == "missing_text":
        return [
            {
                "id": "doc-111",
                "code_blocks": ["print('no text here')"]
            }
        ]
    if doc_type == "missing_code":
        return [
            {
                "id": "doc-111",
                "chunk_text": (
                    "Snippet 1: [[CODE_BLOCK_0]], Snippet 2: [[CODE_BLOCK_1]]"
                ),
                "code_blocks": ["print('Only one snippet')"]
            }
        ]
    if doc_type == "plain":
        return [
            {
                "id": "doc-111",
                "chunk_text": "Plugin documentation text",
                "code_blocks": []
            }
        ]
    return []


def test_execute_search_tools_skips_unknown_tool(caplog):
    """Test that unknown/hallucinated tool names do not crash the pipeline."""
    # Enable Pytest to capture the custom 'API' logger warnings
    logging.getLogger("API").propagate = True

    tool_calls = [
        {"tool": "hallucinated_tool_name", "params": {"query": "test"}}
    ]

    # Call via the module namespace to avoid "private import" linter errors
    with caplog.at_level(logging.WARNING):
        # pylint: disable=protected-access
        result = chat_service._execute_search_tools(tool_calls)

    assert result == ""
    assert "Unknown tool 'hallucinated_tool_name'" in caplog.text


def test_get_chatbot_reply_with_file_attachment(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test get_chatbot_reply with file attachments exercises
    _process_file_context and _format_user_message_for_memory."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Reply with file context"

    files = [FileAttachment(
        filename="test.txt",
        type=FileType.TEXT,
        content="File content here",
        mime_type="text/plain"
    )]

    response = get_chatbot_reply("session-id", "Analyze this file", files)

    assert isinstance(response, ChatResponse)
    assert response.reply == "Reply with file context"
    mock_chat_memory.add_user_message.assert_called_once()
    mock_chat_memory.add_ai_message.assert_called_once_with(
        "Reply with file context")


def test_get_chatbot_reply_memory_updated_correctly(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test that memory is updated with both user message and AI reply."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = "Some context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "AI response"

    get_chatbot_reply("session-id", "User message")

    mock_chat_memory.add_user_message.assert_called_once_with("User message")
    mock_chat_memory.add_ai_message.assert_called_once_with("AI response")


def test_get_chatbot_reply_empty_context(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test get_chatbot_reply when retrieve_context returns empty string."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = ""
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Fallback reply"

    response = get_chatbot_reply("session-id", "Unknown query")

    assert isinstance(response, ChatResponse)
    assert response.reply == "Fallback reply"


def test_get_chatbot_reply_prompt_builder_called_with_context(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test that build_prompt is called with the retrieved context."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = "Important context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Response"

    get_chatbot_reply("session-id", "My query")

    mock_prompt_builder.assert_called_once()
    call_args = mock_prompt_builder.call_args
    assert "Important context" in str(call_args)


def test_get_chatbot_reply_multiple_file_attachments(
    mock_get_session,
    mock_retrieve_context,
    mock_prompt_builder,
    mock_llm_provider,
    mocker
):
    """Test get_chatbot_reply with multiple file attachments."""
    mock_chat_memory = mocker.MagicMock()
    mock_session = mock_get_session.return_value
    mock_session.chat_memory = mock_chat_memory

    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Multi-file reply"

    files = [
        FileAttachment(
            filename="file1.txt",
            type=FileType.TEXT,
            content="Content of file 1",
            mime_type="text/plain"
        ),
        FileAttachment(
            filename="file2.txt",
            type=FileType.TEXT,
            content="Content of file 2",
            mime_type="text/plain"
        ),
    ]

    response = get_chatbot_reply("session-id", "Analyze these files", files)

    assert isinstance(response, ChatResponse)
    assert response.reply == "Multi-file reply"


PASTED_LOG = "\n".join(
    ["Started by user admin", "[Pipeline] sh"]
    + [f"+ step {i}" for i in range(200)]
    + ["java.lang.NullPointerException at Foo.bar", "[ERROR] BUILD FAILURE", "Finished: FAILURE"]
)


def test_pasted_log_is_searched_with_generated_query(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, mocker
):
    """A pasted log is searched with the short query; the prompt keeps the full paste."""
    mock_get_session.return_value.chat_memory = mocker.MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.side_effect = ["NullPointerException BUILD FAILURE", "Answer"]

    response = get_chatbot_reply("session-id", PASTED_LOG)

    assert response.reply == "Answer"
    mock_retrieve_context.assert_called_once_with("NullPointerException BUILD FAILURE")
    assert mock_prompt_builder.call_args[0][0] == PASTED_LOG
    query_prompt = mock_llm_provider.generate.call_args_list[0].kwargs["prompt"]
    assert "step 0" not in query_prompt
    assert "NullPointerException" in query_prompt


def test_plain_question_is_searched_as_typed(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, mocker
):
    """A normal question goes to retrieval unchanged, with no extra LLM call."""
    mock_get_session.return_value.chat_memory = mocker.MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Answer"

    get_chatbot_reply("session-id", "How do I install a plugin?")

    mock_retrieve_context.assert_called_once_with("How do I install a plugin?")
    assert mock_llm_provider.generate.call_count == 1


def test_pasted_log_falls_back_to_full_text_when_query_fails(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, mocker
):
    """If the query cannot be generated, retrieval uses the message as typed."""
    mock_get_session.return_value.chat_memory = mocker.MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.side_effect = [RuntimeError("provider failure"), "Answer"]

    response = get_chatbot_reply("session-id", PASTED_LOG)

    assert response.reply == "Answer"
    mock_retrieve_context.assert_called_once_with(PASTED_LOG)


def test_stream_builds_query_and_retrieves_off_the_event_loop(mocker, mock_llm_provider):
    """The streaming path uses the same retrieval query, built and searched in a worker thread."""
    calling_threads = {}

    def query_reply(**_kwargs):
        calling_threads["query"] = threading.get_ident()
        return "NullPointerException BUILD FAILURE"

    def retrieve_reply(_query):
        calling_threads["retrieve"] = threading.get_ident()
        return "Context"

    mocker.patch(
        "api.services.chat_service.get_session_async",
        new=mocker.AsyncMock(return_value=MagicMock(chat_memory=MagicMock())))
    retrieve = mocker.patch(
        "api.services.chat_service.retrieve_context", side_effect=retrieve_reply)
    mocker.patch("api.services.chat_service.build_prompt", return_value="Built prompt")
    mock_llm_provider.generate.side_effect = query_reply

    async def fake_stream(**_kwargs):
        yield "Answer"

    mock_llm_provider.generate_stream = fake_stream

    async def collect():
        calling_threads["loop"] = threading.get_ident()
        return [token async for token in get_chatbot_reply_stream("session-id", PASTED_LOG)]

    assert asyncio.run(collect()) == ["Answer"]
    retrieve.assert_called_once_with("NullPointerException BUILD FAILURE")
    assert calling_threads["query"] != calling_threads["loop"]
    assert calling_threads["retrieve"] != calling_threads["loop"]


def test_pasted_log_falls_back_to_full_text_when_query_is_too_long(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, mocker
):
    """A generated query over the length cap is not used; retrieval uses the message as typed."""
    mock_get_session.return_value.chat_memory = mocker.MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    too_long_query = "x" * (chat_service.MAX_LOG_SEARCH_QUERY_CHARS + 1)
    mock_llm_provider.generate.side_effect = [too_long_query, "Answer"]

    response = get_chatbot_reply("session-id", PASTED_LOG)

    assert response.reply == "Answer"
    mock_retrieve_context.assert_called_once_with(PASTED_LOG)


ANALYZE_BUILD_MESSAGE = "Analyze this Jenkins Build Failure.\nBuild #42 (shop » main #42)"


def attach(content, filename="jenkins-build.log"):
    """Attach a text file, by default like the "Analyze Build Failure" action does."""
    return FileAttachment(
        filename=filename, type=FileType.TEXT, content=content, mime_type="text/plain")


def test_attached_build_log_is_searched_with_generated_query(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, mocker
):
    """An attached build log is searched like a pasted one; the prompt keeps message and file."""
    mock_get_session.return_value.chat_memory = mocker.MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.side_effect = ["NullPointerException BUILD FAILURE", "Answer"]

    response = get_chatbot_reply("session-id", ANALYZE_BUILD_MESSAGE, [attach(PASTED_LOG)])

    assert response.reply == "Answer"
    mock_retrieve_context.assert_called_once_with("NullPointerException BUILD FAILURE")
    query_prompt = mock_llm_provider.generate.call_args_list[0].kwargs["prompt"]
    assert "step 0" not in query_prompt
    assert "NullPointerException" in query_prompt
    prompt_message, prompt_context = mock_prompt_builder.call_args[0][:2]
    assert prompt_message == ANALYZE_BUILD_MESSAGE
    assert PASTED_LOG in prompt_context


@pytest.mark.parametrize(
    "query", [RuntimeError("provider failure"), "", "x" * 501], ids=["error", "empty", "too long"])
def test_attached_build_log_falls_back_to_the_message(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, query
):
    """Without a usable query the message is searched, never the text of the file."""
    mock_get_session.return_value.chat_memory = MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.side_effect = [query, "Answer"]

    get_chatbot_reply("session-id", ANALYZE_BUILD_MESSAGE, [attach(PASTED_LOG)])

    mock_retrieve_context.assert_called_once_with(ANALYZE_BUILD_MESSAGE)


@pytest.mark.parametrize("files", [
    None,
    [],
    [attach(PASTED_LOG, "deploy.groovy")],
    [attach(PASTED_LOG, "old-jenkins-build.log")],
    [attach(PASTED_LOG, "jenkins-build.log.txt")],
])
def test_question_without_a_build_log_is_searched_as_typed(
    mock_get_session, mock_retrieve_context, mock_prompt_builder, mock_llm_provider, files
):
    """Without files, or with any other file, a question is searched as typed."""
    mock_get_session.return_value.chat_memory = MagicMock()
    mock_retrieve_context.return_value = "Context"
    mock_prompt_builder.return_value = "Built prompt"
    mock_llm_provider.generate.return_value = "Answer"

    get_chatbot_reply("session-id", "How do I add a stage?", files)

    mock_retrieve_context.assert_called_once_with("How do I add a stage?")
    assert mock_llm_provider.generate.call_count == 1


# Tool calls in the format RETRIEVER_AGENT_PROMPT asks for, including a null plugin_name.
PROMPT_FORMAT_TOOL_CALLS = [
    {
        "tool": "search_plugin_docs",
        "params": {
            "query": "how to configure credentials for a jenkins plugin",
            "keywords": "plugin credentials configuration",
            "plugin_name": None,
        },
    },
    {
        "tool": "search_jenkins_docs",
        "params": {"query": "jenkins credentials configuration", "keywords": "credentials"},
    },
]


def autospec_tool_registry(mocker):
    """Replace the search tools with mocks that keep their signatures.

    A call with a missing or unexpected parameter raises TypeError, like the real tools.
    """
    registry = {}
    for name, tool_fn in TOOL_REGISTRY.items():
        mock_tool = create_autospec(tool_fn)
        mock_tool.return_value = f"{name} output"
        registry[name] = mock_tool
    mocker.patch.object(chat_service, "TOOL_REGISTRY", MappingProxyType(registry))
    return registry


def test_get_agent_tool_calls_keeps_valid_calls_with_null_plugin_name(mocker):
    """Test that tool calls in the format the prompt asks for are not replaced by the default."""
    mocker.patch.object(
        chat_service, "generate_answer", return_value=json.dumps(PROMPT_FORMAT_TOOL_CALLS)
    )

    # pylint: disable=protected-access
    tool_calls = chat_service._get_agent_tool_calls("missing plugin dependency")

    assert tool_calls == PROMPT_FORMAT_TOOL_CALLS


@pytest.mark.parametrize(
    "llm_output",
    [
        "not json",
        json.dumps({"tool": "search_jenkins_docs"}),
        json.dumps([{"tool": "search_jenkins_docs", "params": {"query": "q"}}]),
    ],
)
def test_get_agent_tool_calls_falls_back_to_default_calls(mocker, llm_output):
    """Test that invalid tool calls from the LLM are replaced by the default calls."""
    mocker.patch.object(chat_service, "generate_answer", return_value=llm_output)

    # pylint: disable=protected-access
    tool_calls = chat_service._get_agent_tool_calls("install jenkins")

    assert tool_calls == get_default_tools_call("install jenkins")


def test_execute_search_tools_runs_default_calls(mocker):
    """Test that the fallback tool calls can be executed by every search tool."""
    registry = autospec_tool_registry(mocker)

    # pylint: disable=protected-access
    result = chat_service._execute_search_tools(get_default_tools_call("install jenkins"))

    for name, mock_tool in registry.items():
        mock_tool.assert_called_once()
        assert f"{name} output" in result


def test_simple_query_pipeline_reformulates_query_on_low_relevance(mocker):
    """Test that low relevance triggers query reformulation before retrying search."""
    mocker.patch.dict(chat_service.retrieval_config, {"max_reformulate_iterations": 1})
    mock_tool_calls = mocker.patch.object(
        chat_service, "_get_agent_tool_calls", return_value=[]
    )
    mocker.patch.object(
        chat_service,
        "_execute_search_tools",
        side_effect=["irrelevant context", "relevant context"],
    )
    mocker.patch.object(
        chat_service, "_get_query_context_relevance", side_effect=[0, 1]
    )
    mock_reformulate = mocker.patch.object(
        chat_service, "_reformulate_query", return_value="jenkins git plugin ssh setup"
    )
    mock_build_prompt = mocker.patch.object(
        chat_service, "build_prompt", return_value="built prompt"
    )
    mocker.patch.object(chat_service, "generate_answer", return_value="final answer")

    # pylint: disable=protected-access
    reply = chat_service._get_reply_simple_query_pipeline("How to set up Git?", None)

    assert reply == "final answer"
    assert [call.args[0] for call in mock_tool_calls.call_args_list] == [
        "How to set up Git?",
        "jenkins git plugin ssh setup",
    ]
    mock_reformulate.assert_called_once_with(
        "How to set up Git?",
        "irrelevant context",
        fallback_query="How to set up Git?",
    )
    mock_build_prompt.assert_called_once_with(
        "How to set up Git?", "relevant context", None
    )


def test_simple_query_pipeline_two_rewrites_anchored_to_original_query(mocker):
    """Test three retrieval passes with relevance [0, 0, 1] anchor rewrites to original query."""
    mocker.patch.dict(chat_service.retrieval_config, {"max_reformulate_iterations": 2})
    mock_tool_calls = mocker.patch.object(
        chat_service, "_get_agent_tool_calls", return_value=[]
    )
    mocker.patch.object(
        chat_service,
        "_execute_search_tools",
        side_effect=["context pass 1", "context pass 2", "context pass 3"],
    )
    mock_relevance = mocker.patch.object(
        chat_service, "_get_query_context_relevance", side_effect=[0, 0, 1]
    )
    mock_reformulate = mocker.patch.object(
        chat_service,
        "_reformulate_query",
        side_effect=["jenkins git ssh key setup", "jenkins git plugin credentials error"],
    )
    mock_build_prompt = mocker.patch.object(
        chat_service, "build_prompt", return_value="built prompt"
    )
    mocker.patch.object(chat_service, "generate_answer", return_value="final answer")

    # pylint: disable=protected-access
    reply = chat_service._get_reply_simple_query_pipeline("How to set up Git?", None)

    assert reply == "final answer"
    assert [call.args[0] for call in mock_tool_calls.call_args_list] == [
        "How to set up Git?",
        "jenkins git ssh key setup",
        "jenkins git plugin credentials error",
    ]
    assert [call.args for call in mock_relevance.call_args_list] == [
        ("How to set up Git?", "context pass 1"),
        ("jenkins git ssh key setup", "context pass 2"),
        ("jenkins git plugin credentials error", "context pass 3"),
    ]
    assert mock_reformulate.call_args_list == [
        mocker.call(
            "How to set up Git?",
            "context pass 1",
            fallback_query="How to set up Git?",
        ),
        mocker.call(
            "How to set up Git?",
            "context pass 2",
            fallback_query="jenkins git ssh key setup",
        ),
    ]
    mock_build_prompt.assert_called_once_with(
        "How to set up Git?", "context pass 3", None
    )


def test_simple_query_pipeline_skips_reformulation_after_final_attempt(mocker):
    """Test no extra reformulation occurs once retries are exhausted."""
    mocker.patch.dict(chat_service.retrieval_config, {"max_reformulate_iterations": 1})
    mock_tool_calls = mocker.patch.object(
        chat_service, "_get_agent_tool_calls", return_value=[]
    )
    mocker.patch.object(chat_service, "_execute_search_tools", return_value="weak")
    mocker.patch.object(chat_service, "_get_query_context_relevance", return_value=0)
    mock_reformulate = mocker.patch.object(
        chat_service, "_reformulate_query", return_value="rewritten query"
    )

    # pylint: disable=protected-access
    reply = chat_service._get_reply_simple_query_pipeline("Original question", None)

    assert reply == (
        "Unfortunately we are not able to respond to your question about Original question."
    )
    assert mock_tool_calls.call_count == 2
    mock_reformulate.assert_called_once_with(
        "Original question", "weak", fallback_query="Original question"
    )


def test_simple_query_pipeline_does_not_reformulate_when_first_pass_is_relevant(mocker):
    """Test that a relevant first pass exits immediately without reformulation."""
    mocker.patch.dict(chat_service.retrieval_config, {"max_reformulate_iterations": 2})
    mocker.patch.object(chat_service, "_get_agent_tool_calls", return_value=[])
    mocker.patch.object(chat_service, "_execute_search_tools", return_value="good ctx")
    mocker.patch.object(chat_service, "_get_query_context_relevance", return_value=1)
    mock_reformulate = mocker.patch.object(chat_service, "_reformulate_query")
    mocker.patch.object(chat_service, "build_prompt", return_value="prompt")
    mocker.patch.object(chat_service, "generate_answer", return_value="ok")

    # pylint: disable=protected-access
    reply = chat_service._get_reply_simple_query_pipeline("Good question", None)

    assert reply == "ok"
    mock_reformulate.assert_not_called()


@pytest.mark.parametrize(
    ("llm_output", "expected"),
    [
        ("  jenkins git credentials setup  ", "jenkins git credentials setup"),
        ('"jenkins git credentials setup"', "jenkins git credentials setup"),
        ("'jenkins git credentials setup'", "jenkins git credentials setup"),
        ("`jenkins git credentials setup`", "jenkins git credentials setup"),
        ("\n  jenkins   git\tsetup  \n", "jenkins git setup"),
        ("   ", "previous query"),
        ("", "previous query"),
        ('""', "previous query"),
        ("---", "previous query"),
        (
            "jenkins git setup\nI rewrote this because the previous context was unrelated.",
            "previous query",
        ),
        (
            "a" * (chat_service.MAX_REFORMULATED_QUERY_CHARS + 1),
            "previous query",
        ),
    ],
)
def test_reformulate_query_normalizes_and_falls_back(mocker, llm_output, expected):
    """Test _reformulate_query normalizes valid rewrites and rejects unusable outputs."""
    long_original = "how to configure git credentials in jenkins " * 30
    mock_generate = mocker.patch.object(
        chat_service, "generate_answer", return_value=llm_output
    )

    # pylint: disable=protected-access
    result = chat_service._reformulate_query(
        long_original, "context", fallback_query="previous query"
    )

    assert result == expected
    assert mock_generate.call_args.kwargs["max_tokens"] == (
        chat_service.MAX_REFORMULATED_QUERY_TOKENS
    )
