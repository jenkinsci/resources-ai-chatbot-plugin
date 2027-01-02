"""Unit Tests for extract_chunk_docs module."""

from unittest.mock import Mock, patch
from data.chunking.chunking_utils import get_text_splitter
from data.chunking.extract_chunk_docs import (
    process_page,
    extract_chunks
)


@patch("data.chunking.extract_chunk_docs.build_chunk_dict")
@patch("data.chunking.extract_chunk_docs.assign_code_blocks_to_chunks")
@patch("data.chunking.extract_chunk_docs.extract_code_blocks")
@patch("data.chunking.extract_chunk_docs.extract_title")
def test_process_page_builds_chunks(
    mock_extract_title,
    mock_extract_code_blocks,
    mock_assign_chunks,
    mock_build_chunk_dict
):
    """Test it builds chunk dicts from content, and logs warning when no placeholders are found."""
    url = "http://example.com"
    html = "<html><body><h1>Title</h1><pre>code</pre></body></html>"
    text_splitter = Mock()
    text_splitter.split_text.return_value = ["chunk1", "chunk2"]

    mock_extract_title.return_value = "Mocked Title"
    mock_extract_code_blocks.return_value = ["code block"]
    mock_assign_chunks.return_value = [
        {"chunk_text": "chunk1", "code_blocks": ["code block"]}
    ]
    mock_build_chunk_dict.return_value = "chunk dict"

    # Patch logger to avoid real logging
    with patch("data.chunking.extract_chunk_docs.logger") as mock_logger:
        result = process_page(url, html, text_splitter)

        mock_extract_title.assert_called_once()
        mock_extract_code_blocks.assert_called_once()
        text_splitter.split_text.assert_called_once()
        mock_assign_chunks.assert_called_once()
        mock_build_chunk_dict.assert_called_once()
        assert result == ["chunk dict"]

        # Test warning logic when placeholder missing
        mock_extract_code_blocks.return_value = ["code block"]
        soup_text = "<html><body><pre>code</pre></body></html>"
        text_splitter.split_text.reset_mock()
        mock_assign_chunks.reset_mock()
        mock_build_chunk_dict.reset_mock()
        mock_logger.warning.reset_mock()

        process_page(url, soup_text, text_splitter)
        # Should log a warning because no placeholder
        mock_logger.warning.assert_called()


@patch("data.chunking.extract_chunk_docs.process_page")
@patch("data.chunking.extract_chunk_docs.get_text_splitter")
def test_extract_chunks_aggregates_chunks(mock_get_splitter, mock_process_page):
    """Test extract_chunks processes all docs and aggregates the chunks."""
    docs = {
        "http://a": "<html></html>",
        "http://b": "<html></html>"
    }

    mock_get_splitter.return_value = "splitter"
    chunk_a1 = {"chunk_text": "chunk A1", "code_blocks": []}
    chunk_a2 = {"chunk_text": "chunk A2", "code_blocks": []}
    chunk_b1 = {"chunk_text": "chunk B1", "code_blocks": []}
    mock_process_page.side_effect = [
        [chunk_a1, chunk_a2],
        [chunk_b1]
    ]

    result = extract_chunks(docs)

    mock_get_splitter.assert_called_once_with(500, 100)
    assert mock_process_page.call_count == 2
    assert result == [chunk_a1, chunk_a2, chunk_b1]


@patch("data.chunking.extract_chunk_docs.process_page")
def test_extract_chunks_skips_repeated_chunks(mock_process_page):
    """Test extract_chunks keeps only the first copy of a repeated chunk."""
    docs = {
        "http://a": "<html></html>",
        "http://b": "<html></html>"
    }
    first = {"id": "1", "chunk_text": "same text", "code_blocks": []}
    same_page = {"id": "2", "chunk_text": "same text", "code_blocks": []}
    other_page = {"id": "3", "chunk_text": "same text", "code_blocks": []}
    other_code = {"id": "4", "chunk_text": "same text", "code_blocks": ["print(1)"]}
    mock_process_page.side_effect = [
        [first, same_page],
        [other_page, other_code]
    ]

    result = extract_chunks(docs)

    assert result == [first, other_code]


@patch("data.chunking.extract_chunk_docs.process_page")
def test_extract_chunks_ignores_placeholder_numbers(mock_process_page):
    """Test extract_chunks skips a repeat whose code block only has another number."""
    first = {"id": "1", "chunk_text": "Run [[CODE_BLOCK_3]]", "code_blocks": ["git init"]}
    repeat = {"id": "2", "chunk_text": "Run [[CODE_BLOCK_9]]", "code_blocks": ["git init"]}
    other_code = {"id": "3", "chunk_text": "Run [[CODE_BLOCK_12]]", "code_blocks": ["git clone"]}
    mock_process_page.return_value = [first, repeat, other_code]

    result = extract_chunks({"http://a": "<html></html>"})

    assert result == [first, other_code]


def test_process_page_keeps_class_names_and_sentences_whole():
    """Test that a chunk has the text as it is shown on the page."""
    html = (
        '<div><h1>Extensions</h1>'
        '<p><a href="#">Git</a>: hudson.<wbr/>plugins.<wbr/>git.<wbr/><strong>GitSCM</strong></p>'
        '<p>Add it to a <code>Jenkinsfile</code>:</p><pre>checkout scm</pre></div>'
    )

    chunks = process_page("http://example.com", html, get_text_splitter(500, 100))

    assert [chunk["chunk_text"] for chunk in chunks] == [
        "Extensions\nGit: hudson.plugins.git.GitSCM\nAdd it to a Jenkinsfile:\n[[CODE_BLOCK_0]]"
    ]
    assert chunks[0]["code_blocks"] == ["checkout scm"]
