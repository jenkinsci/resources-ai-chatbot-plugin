"""Unit tests for query reformulation in the simple query pipeline (#191)."""

from unittest.mock import MagicMock

import pytest

from api.services import chat_service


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
        chat_service, "_generate_answer_with_status", return_value=(llm_output, True)
    )

    # pylint: disable=protected-access
    result = chat_service._reformulate_query(
        long_original, "context", fallback_query="previous query"
    )

    assert result == expected
    assert mock_generate.call_args.kwargs["max_tokens"] == (
        chat_service.MAX_REFORMULATED_QUERY_TOKENS
    )


def test_reformulate_query_falls_back_when_provider_fails(mocker):
    """Test _reformulate_query keeps previous query when the model provider raises."""
    mock_provider = MagicMock()
    mock_provider.generate.side_effect = RuntimeError("provider unavailable")
    mocker.patch.object(
        chat_service, "get_current_provider", return_value=mock_provider
    )

    # pylint: disable=protected-access
    result = chat_service._reformulate_query(
        "How do I rotate Jenkins agent secrets?",
        "weak context",
        fallback_query="previous query",
    )

    assert result == "previous query"
    assert mock_provider.generate.call_args.kwargs["max_tokens"] == (
        chat_service.MAX_REFORMULATED_QUERY_TOKENS
    )


def test_simple_query_pipeline_keeps_query_when_rewrite_provider_fails(mocker):
    """Test failing rewrite calls do not search the user-facing error message."""
    question = "How do I rotate Jenkins agent secrets?"
    mocker.patch.dict(chat_service.retrieval_config, {"max_reformulate_iterations": 2})
    mock_tool_calls = mocker.patch.object(
        chat_service, "_get_agent_tool_calls", return_value=[]
    )
    mocker.patch.object(chat_service, "_execute_search_tools", return_value="weak")
    mocker.patch.object(
        chat_service, "_get_query_context_relevance", side_effect=[0, 0, 0]
    )
    mock_provider = MagicMock()
    mock_provider.generate.side_effect = RuntimeError("provider unavailable")
    mocker.patch.object(
        chat_service, "get_current_provider", return_value=mock_provider
    )

    # pylint: disable=protected-access
    reply = chat_service._get_reply_simple_query_pipeline(question, None)

    assert [call.args[0] for call in mock_tool_calls.call_args_list] == [
        question,
        question,
        question,
    ]
    assert mock_provider.generate.call_count == 2
    assert reply == f"Unfortunately we are not able to respond to your question about {question}."
