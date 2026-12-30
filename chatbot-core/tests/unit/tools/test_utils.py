"""Unit tests for api/tools/utils.py."""

import inspect
import re
from unittest.mock import MagicMock, patch, mock_open

import pytest

from api.tools.tools import TOOL_REGISTRY
from api.tools.utils import (
    CODE_BLOCK_PLACEHOLDER_PATTERN,
    make_placeholder_replacer,
    filter_retrieved_data,
    get_default_tools_call,
    validate_tool_calls,
    extract_chunks_content,
    get_inverted_scores,
    extract_top_chunks,
    retrieve_documents,
    is_valid_plugin,
)


class TestMakePlaceholderReplacer:
    """Tests for the code block placeholder replacer factory."""

    @staticmethod
    def _apply(text, code_blocks, logger):
        replace = make_placeholder_replacer(code_blocks, text, "chunk-1", logger)
        return re.sub(CODE_BLOCK_PLACEHOLDER_PATTERN, replace, text)

    def test_returns_code_blocks_in_order(self):
        """Test that in-order placeholders get the code blocks in order."""
        logger = MagicMock()

        result = self._apply("[[CODE_BLOCK_0]] [[CODE_BLOCK_1]]", ["a", "b"], logger)

        assert result == "a b"
        logger.warning.assert_not_called()

    def test_uses_placeholder_number_not_text_order(self):
        """Test that an inline snippet before a fenced block gets its own code block."""
        logger = MagicMock()

        result = self._apply(
            "[[CODE_SNIPPET_2]] [[CODE_BLOCK_0]] [[CODE_SNIPPET_3]] [[CODE_BLOCK_1]]",
            ["block0", "block1", "snippet2", "snippet3"],
            logger,
        )

        assert result == "snippet2 block0 snippet3 block1"
        logger.warning.assert_not_called()

    def test_numbers_need_not_start_at_zero(self):
        """Test that a chunk's placeholders map by their position among its own numbers."""
        result = self._apply("[[CODE_SNIPPET_9]] [[CODE_BLOCK_4]]", ["b4", "s9"], MagicMock())

        assert result == "s9 b4"

    def test_returns_missing_code_when_exhausted(self):
        """Test that a placeholder without a code block returns the fallback."""
        result = self._apply("[[CODE_BLOCK_0]] [[CODE_BLOCK_1]] [[CODE_BLOCK_2]]", ["a", "b"],
                             MagicMock())

        assert result == "a b [MISSING_CODE]"

    def test_logs_warning_when_exhausted(self):
        """Test that running out of code blocks logs a warning with the item id."""
        logger = MagicMock()

        self._apply("[[CODE_BLOCK_0]]", [], logger)

        logger.warning.assert_called_once_with(
            "More placeholders than code blocks in chunk with ID %s", "chunk-1"
        )


class TestFilterRetrievedData:
    """Tests for filtering retrieved chunks by plugin name."""

    def test_keeps_title_with_different_formatting(self):
        """Test that case, spaces and hyphens are ignored when matching titles."""
        chunk = {"metadata": {"title": "git-plugin"}}

        chunks, scores = filter_retrieved_data([chunk], [0.3], "Git Plugin")

        assert chunks == [chunk]
        assert scores == [0.3]

    def test_removes_nonmatching_chunk_and_score(self):
        """Retain the order and scores of matches on either side of an unrelated chunk."""
        git_plugin = {"metadata": {"title": "git-plugin"}}
        git_client = {"metadata": {"title": "git-client"}}
        another_match = {"metadata": {"title": "Git Plugin"}}

        chunks, scores = filter_retrieved_data(
            [git_plugin, git_client, another_match], [9, 6, 4], "Git Plugin"
        )

        assert chunks == [git_plugin, another_match]
        assert scores == [9, 4]

    def test_no_matches_return_empty_lists(self):
        """Discard all scores when no chunks match the requested plugin."""
        chunk = {"metadata": {"title": "git-client"}}

        assert filter_retrieved_data([chunk], [0.2], "Git Plugin") == ([], [])

    def test_empty_inputs_return_empty_lists(self):
        """Test that empty inputs give back two empty lists."""
        assert filter_retrieved_data([], [], "Git Plugin") == ([], [])


class TestGetDefaultToolsCall:
    """Tests for the default list of tool calls."""

    def test_returns_all_tools(self):
        """Test that there is one call for every search tool."""
        calls = get_default_tools_call("install jenkins")

        assert [call["tool"] for call in calls] == [
            "search_jenkins_docs",
            "search_plugin_docs",
            "search_stackoverflow_threads",
            "search_community_threads",
        ]

    def test_uses_query_in_every_call(self):
        """Test that every call gets the user query."""
        calls = get_default_tools_call("install jenkins")

        for call in calls:
            assert call["params"]["query"] == "install jenkins"

    def test_plugin_name_is_none(self):
        """Test that the plugin search is not limited to one plugin."""
        calls = get_default_tools_call("install jenkins")
        plugin_call = next(call for call in calls if call["tool"] == "search_plugin_docs")

        assert plugin_call["params"]["plugin_name"] is None

    def test_passes_keywords_to_tools_that_require_them(self):
        """Test that the hybrid search tools get the query as their keywords."""
        calls = get_default_tools_call("install jenkins")
        keywords = {call["tool"]: call["params"].get("keywords") for call in calls}

        assert keywords == {
            "search_jenkins_docs": "install jenkins",
            "search_plugin_docs": "install jenkins",
            "search_stackoverflow_threads": None,
            "search_community_threads": "install jenkins",
        }

    def test_default_calls_pass_validation(self):
        """Test that the fallback tool calls respect the tool call contract."""
        assert validate_tool_calls(get_default_tools_call("install jenkins"), MagicMock())

    def test_default_calls_match_tool_function_signatures(self):
        """Test that every default call can be made with the registered tool function."""
        for call in get_default_tools_call("install jenkins"):
            assert_callable_with_registered_tool(call)


def assert_callable_with_registered_tool(call):
    """Bind a tool call's params to its registered function, as _execute_search_tools calls it.

    Raises TypeError if a required parameter is missing or an unexpected one is given.
    """
    signature = inspect.signature(TOOL_REGISTRY[call["tool"]])
    params = dict(call["params"])
    if "logger" in signature.parameters:
        params["logger"] = MagicMock()
    signature.bind(**params)


# The two tool call examples given to the LLM in RETRIEVER_AGENT_PROMPT.
PROMPT_EXAMPLE_WITH_PLUGIN = [
    {
        "tool": "search_plugin_docs",
        "params": {
            "query": "jenkins slack plugin stops working after pipeline failure",
            "keywords": "slack plugin pipeline failure",
            "plugin_name": "slack",
        },
    },
    {
        "tool": "search_stackoverflow_threads",
        "params": {"query": "jenkins slack plugin stops working after pipeline failure"},
    },
]
PROMPT_EXAMPLE_WITHOUT_PLUGIN = [
    {
        "tool": "search_plugin_docs",
        "params": {
            "query": "jenkins plugin missing dependency error after upgrade",
            "keywords": "plugin missing dependency upgrade",
            "plugin_name": None,
        },
    },
    {
        "tool": "search_stackoverflow_threads",
        "params": {"query": "jenkins plugin dependency error after upgrade"},
    },
    {
        "tool": "search_community_threads",
        "params": {
            "query": "jenkins plugin dependency resolution failure after upgrade",
            "keywords": "plugin missing dependency upgrade",
        },
    },
]


class TestValidateToolCalls:
    """Tests for validating LLM tool calls against the tool signatures."""

    @pytest.mark.parametrize(
        "tool_calls", [PROMPT_EXAMPLE_WITH_PLUGIN, PROMPT_EXAMPLE_WITHOUT_PLUGIN]
    )
    def test_accepts_prompt_examples(self, tool_calls):
        """Test that the tool calls the prompt asks for are accepted."""
        assert validate_tool_calls(tool_calls, MagicMock())

    def test_accepts_plugin_docs_call_without_plugin_name(self):
        """Test that plugin_name can be left out, since the tool defaults it to None."""
        tool_calls = [
            {"tool": "search_plugin_docs", "params": {"query": "q", "keywords": "k"}}
        ]

        assert validate_tool_calls(tool_calls, MagicMock())

    @pytest.mark.parametrize(
        "tool", ["search_plugin_docs", "search_jenkins_docs", "search_community_threads"]
    )
    def test_rejects_call_without_keywords(self, tool):
        """Test that a call missing a required parameter is rejected, not raised."""
        tool_calls = [{"tool": tool, "params": {"query": "q"}}]

        assert not validate_tool_calls(tool_calls, MagicMock())

    def test_rejects_unexpected_param(self):
        """Test that a parameter the tool function does not accept is rejected."""
        tool_calls = [
            {"tool": "search_stackoverflow_threads", "params": {"query": "q", "keywords": "k"}}
        ]

        assert not validate_tool_calls(tool_calls, MagicMock())

    def test_rejects_wrong_param_type(self):
        """Test that a parameter of the wrong type is rejected."""
        tool_calls = [
            {"tool": "search_jenkins_docs", "params": {"query": "q", "keywords": ["k"]}}
        ]

        assert not validate_tool_calls(tool_calls, MagicMock())

    def test_rejects_unknown_tool(self):
        """Test that a tool that does not exist is rejected."""
        tool_calls = [{"tool": "search_everything", "params": {"query": "q"}}]

        assert not validate_tool_calls(tool_calls, MagicMock())

    @pytest.mark.parametrize("params", [None, "q", ["q"]])
    def test_rejects_params_that_are_not_a_dict(self, params):
        """Test that non-dict params are rejected without raising."""
        tool_calls = [{"tool": "search_stackoverflow_threads", "params": params}]

        assert not validate_tool_calls(tool_calls, MagicMock())

    @pytest.mark.parametrize("tool_calls", [{"tool": "x"}, "q", 1, None, ["q"]])
    def test_rejects_payload_that_is_not_a_list_of_calls(self, tool_calls):
        """Test that a parsed payload of the wrong shape is rejected without raising."""
        assert not validate_tool_calls(tool_calls, MagicMock())

    def test_accepted_calls_match_tool_functions(self):
        """Test that every accepted call can be made with the registered tool function."""
        for call in PROMPT_EXAMPLE_WITH_PLUGIN + PROMPT_EXAMPLE_WITHOUT_PLUGIN:
            assert_callable_with_registered_tool(call)


class TestExtractChunksContent:
    """Tests for building the context string from chunks."""

    def test_replaces_placeholders_with_code_blocks(self):
        """Test that placeholders are replaced with the chunk's code blocks."""
        chunk = {
            "id": "chunk-1",
            "chunk_text": "Build with [[CODE_BLOCK_0]] and run [[CODE_SNIPPET_1]]",
            "code_blocks": ["mvn package", "java -jar jenkins.war"],
        }

        result = extract_chunks_content([chunk], MagicMock())

        assert result == "Build with mvn package and run java -jar jenkins.war"

    def test_uses_placeholder_number_when_inline_code_precedes_fenced_block(self):
        """Test that each placeholder gets its own code block when numbers are out of text order.

        The Discourse chunker numbers fenced blocks before inline code, so an inline
        snippet can come before a fenced block in the text but have a higher number.
        code_blocks is stored sorted by placeholder number (issue #645).
        """
        chunk = {
            "id": "chunk-1",
            "chunk_text": (
                "so that [[CODE_SNIPPET_3]] commands could run on the node:\n\n"
                "[[CODE_BLOCK_0]]\n\n"
                "It hangs after [[CODE_SNIPPET_4]] is executed:\n\n"
                "[[CODE_BLOCK_1]]"
            ),
            "code_blocks": [
                "pipeline { agent any }",
                "process apparently never started",
                "kubectl get pods",
                "kubectl exec",
            ],
        }

        result = extract_chunks_content([chunk], MagicMock())

        assert result == (
            "so that kubectl get pods commands could run on the node:\n\n"
            "pipeline { agent any }\n\n"
            "It hangs after kubectl exec is executed:\n\n"
            "process apparently never started"
        )

    def test_joins_chunks_with_blank_line(self):
        """Test that chunk texts are separated by a blank line."""
        chunks = [
            {"id": "chunk-1", "chunk_text": "first"},
            {"id": "chunk-2", "chunk_text": "second"},
        ]

        result = extract_chunks_content(chunks, MagicMock())

        assert result == "first\n\nsecond"

    def test_skips_chunk_without_id(self):
        """Test that a chunk without an id is skipped and a warning is logged."""
        logger = MagicMock()
        chunks = [{"chunk_text": "no id"}, {"id": "chunk-2", "chunk_text": "second"}]

        result = extract_chunks_content(chunks, logger)

        assert result == "second"
        logger.warning.assert_called_once_with(
            "Id of retrieved context not found. Skipping element."
        )

    def test_skips_chunk_without_text(self):
        """Test that a chunk without text is skipped and a warning is logged."""
        logger = MagicMock()
        chunks = [{"id": "chunk-1", "chunk_text": ""}, {"id": "chunk-2", "chunk_text": "second"}]

        result = extract_chunks_content(chunks, logger)

        assert result == "second"
        logger.warning.assert_called_once_with("Text of chunk with ID %s is missing", "chunk-1")

    @patch.dict("api.tools.utils.retrieval_config", {"empty_context_message": "No context"})
    def test_returns_empty_context_message(self):
        """Test that the empty context message is returned when no chunk is valid."""
        result = extract_chunks_content([{"chunk_text": "no id"}], MagicMock())

        assert result == "No context"


class TestGetInvertedScores:
    """Tests for combining semantic and keyword scores."""

    def test_default_weight(self):
        """Test that a chunk found by both searches gets the best score."""
        result = get_inverted_scores(["a", "b", "c"], [0.25, 0.5, 0.75], ["b", "d"], [8.0, 2.0])

        scores = {chunk_id: score for score, chunk_id in result}
        assert scores == {"a": -0.5, "b": -0.75, "c": 0.0, "d": 0.0}

    def test_higher_semantic_weight(self):
        """Test that a higher semantic weight puts the best semantic match first."""
        result = get_inverted_scores(
            ["a", "b", "c"], [0.25, 0.5, 0.75], ["b", "d"], [8.0, 2.0], semantic_weight=0.75
        )

        scores = {chunk_id: score for score, chunk_id in result}
        assert scores == {"a": -0.75, "b": -0.625, "c": 0.0, "d": 0.0}

    def test_invalid_weight_falls_back_to_default(self):
        """Test that a weight outside zero to one is replaced with 0.5."""
        result = get_inverted_scores(
            ["a", "b", "c"], [0.25, 0.5, 0.75], ["b", "d"], [8.0, 2.0], semantic_weight=2
        )

        scores = {chunk_id: score for score, chunk_id in result}
        assert scores == {"a": -0.5, "b": -0.75, "c": 0.0, "d": 0.0}

    def test_only_semantic_results(self):
        """Test scores when keyword search returns nothing."""
        result = get_inverted_scores(["a", "b"], [0.25, 0.75], [], [])

        scores = {chunk_id: score for score, chunk_id in result}
        assert scores == {"a": -0.75, "b": -0.25}

    def test_no_results(self):
        """Test that no results give an empty list."""
        assert get_inverted_scores([], [], [], []) == []


class TestExtractTopChunks:
    """Tests for picking the top chunks from both searches."""

    def test_returns_top_k_chunks_in_order(self):
        """Test that only the best top_k chunks are returned, best first."""
        semantic = [
            {"id": "a", "chunk_text": "text a"},
            {"id": "b", "chunk_text": "text b"},
            {"id": "c", "chunk_text": "text c"},
        ]
        keyword = [
            {"id": "b", "chunk_text": "text b"},
            {"id": "d", "chunk_text": "text d"},
        ]

        result = extract_top_chunks(
            semantic, [0.25, 0.5, 0.75], keyword, [8.0, 2.0], top_k=2, logger=MagicMock()
        )

        assert result == "text b\n\ntext a"

    def test_semantic_weight_changes_order(self):
        """Test that a higher semantic weight changes which chunk comes first."""
        semantic = [
            {"id": "a", "chunk_text": "text a"},
            {"id": "b", "chunk_text": "text b"},
            {"id": "c", "chunk_text": "text c"},
        ]
        keyword = [
            {"id": "b", "chunk_text": "text b"},
            {"id": "d", "chunk_text": "text d"},
        ]

        result = extract_top_chunks(
            semantic, [0.25, 0.5, 0.75], keyword, [8.0, 2.0],
            top_k=2, logger=MagicMock(), semantic_weight=0.75
        )

        assert result == "text a\n\ntext b"

    def test_chunk_in_both_searches_is_not_repeated(self):
        """Test that a chunk found by both searches is returned once."""
        chunk = {"id": "b", "chunk_text": "text b"}

        result = extract_top_chunks([chunk], [0.5], [chunk], [8.0], top_k=5, logger=MagicMock())

        assert result == "text b"

    @patch.dict("api.tools.utils.retrieval_config", {"empty_context_message": "No context"})
    def test_no_results(self):
        """Test that the empty context message is returned when nothing is found."""
        result = extract_top_chunks([], [], [], [], top_k=3, logger=MagicMock())

        assert result == "No context"


class TestRetrieveDocuments:
    """Tests for retrieving documents with semantic and keyword search."""

    @patch.dict(
        "api.tools.utils.retrieval_config",
        {"top_k_semantic": 5, "keyword_threshold": 0.5, "top_k_keyword": 3},
    )
    @patch("api.tools.utils.perform_keyword_search_from_source")
    @patch("api.tools.utils.get_relevant_documents")
    def test_calls_both_searches_with_config(self, mock_semantic, mock_keyword):
        """Test that both searches get the source name and the config values."""
        mock_semantic.return_value = ([], [])
        mock_keyword.return_value = []
        logger = MagicMock()
        model = MagicMock()

        retrieve_documents("how to install jenkins", "install jenkins", logger, "docs", model)

        mock_semantic.assert_called_once_with(
            "how to install jenkins", model, logger=logger, source_name="docs", top_k=5
        )
        mock_keyword.assert_called_once_with(
            "install jenkins", logger, source_name="docs", keyword_threshold=0.5, top_k=3
        )

    @patch("api.tools.utils.perform_keyword_search_from_source")
    @patch("api.tools.utils.get_relevant_documents")
    def test_splits_keyword_results(self, mock_semantic, mock_keyword):
        """Test that keyword results are split into chunks and scores."""
        mock_semantic.return_value = ([{"id": "a"}], [0.25])
        mock_keyword.return_value = [{"chunk": {"id": "b"}, "score": 8.0}]

        result = retrieve_documents("query", "keywords", MagicMock(), "docs", MagicMock())

        assert result == ([{"id": "a"}], [0.25], [{"id": "b"}], [8.0])

    @patch("api.tools.utils.perform_keyword_search_from_source")
    @patch("api.tools.utils.get_relevant_documents")
    def test_empty_results(self, mock_semantic, mock_keyword):
        """Test that empty searches return empty lists."""
        mock_semantic.return_value = ([], [])
        mock_keyword.return_value = []

        result = retrieve_documents("query", "keywords", MagicMock(), "docs", MagicMock())

        assert result == ([], [], [], [])


class TestIsValidPlugin:
    """Tests for validating plugin names against the catalog."""

    @patch(
        "builtins.open",
        new_callable=mock_open,
        read_data='["git", "slack", "workflow-aggregator"]',
    )
    def test_valid_plugin_returns_true(self, _mock_file):
        """Test that a matching plugin returns True regardless of hyphenation or case."""
        assert is_valid_plugin("Git") is True
        assert is_valid_plugin("workflow aggregator") is True
        assert is_valid_plugin("workflow-aggregator") is True

    @patch("builtins.open", new_callable=mock_open, read_data='["git", "slack"]')
    def test_invalid_plugin_returns_false(self, _mock_file):
        """Test that an unknown plugin returns False."""
        assert is_valid_plugin("unknown-plugin") is False

    def test_empty_or_invalid_input_returns_false(self):
        """Test that empty or non-string inputs safely return False without error."""
        assert is_valid_plugin("") is False
        assert is_valid_plugin(None) is False
        assert is_valid_plugin(123) is False

    @patch("builtins.open", side_effect=FileNotFoundError)
    def test_missing_catalog_file_returns_false(self, _mock_file):
        """Test that missing catalog file returns False gracefully without raising."""
        assert is_valid_plugin("git") is False

    @patch("builtins.open", new_callable=mock_open, read_data="invalid json")
    def test_corrupted_catalog_file_returns_false(self, _mock_file):
        """Test that corrupted JSON in catalog returns False gracefully."""
        assert is_valid_plugin("git") is False
