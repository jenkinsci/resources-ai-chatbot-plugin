"""Unit tests for the Jenkins docs filtering logic."""

import json

from data.preprocessing import filter_processed_docs
from data.preprocessing.filter_processed_docs import MAX_LINK_RATIO, link_ratio

GLOSSARY = "<dl>" + "".join(
    f'<dt>Term {i}</dt><dd><a id="term-{i}"></a>'
    f'Runs on the <a href="#controller">controller</a> or an <a href="#agent">agent</a>.</dd>'
    for i in range(20)
) + "</dl>"
INDEX_PAGE = "<ul>" + "".join(
    f'<li><a href="/doc/book/chapter-{i}/">Chapter number {i}</a></li>' for i in range(30)
) + "</ul>"


def test_link_ratio_counts_links_to_other_pages():
    """Test that relative and absolute links to other pages are counted."""
    text = "x" * 70  # 10 words of 7 characters
    html = f'<p>{text}<a href="/doc/"></a><a href="https://example.com/#top"></a></p>'

    assert link_ratio(html) == 0.2


def test_link_ratio_ignores_links_within_the_page():
    """Test that anchors without an href and "#section" links are not counted."""
    html = '<p><a id="agent"></a>An agent runs <a href="#build">builds</a>.</p>'

    assert link_ratio(html) == 0


def test_main_keeps_glossary_and_drops_index_page(tmp_path, monkeypatch):
    """Test that a page linking to its own sections is kept, unlike an index page."""
    input_path = tmp_path / "processed.json"
    output_path = tmp_path / "filtered.json"
    input_path.write_text(json.dumps({
        "developer_docs": {},
        "non_developer_docs": {
            "https://www.jenkins.io/doc/book/glossary/": GLOSSARY,
            "https://www.jenkins.io/doc/book/": INDEX_PAGE,
        },
    }), encoding="utf-8")
    monkeypatch.setattr(filter_processed_docs, "INPUT_PATH", str(input_path))
    monkeypatch.setattr(filter_processed_docs, "OUTPUT_PATH", str(output_path))

    filter_processed_docs.main()

    assert link_ratio(INDEX_PAGE) > MAX_LINK_RATIO
    assert json.loads(output_path.read_text(encoding="utf-8")) == {
        "https://www.jenkins.io/doc/book/glossary": GLOSSARY,
    }
