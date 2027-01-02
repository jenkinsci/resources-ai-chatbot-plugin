"""Tests for documentation link normalization."""

import pytest

from data.collection.docs_crawler import is_valid_url, normalize_url


@pytest.mark.parametrize(
    "link, expected",
    [
        ("https://www.jenkins.io/doc/book/pipeline/syntax#agent",
         "https://www.jenkins.io/doc/book/pipeline/syntax/"),
        ("https://www.jenkins.io/doc/book/pipeline/syntax#steps",
         "https://www.jenkins.io/doc/book/pipeline/syntax/"),
        ("https://www.jenkins.io/doc/book/pipeline/syntax/",
         "https://www.jenkins.io/doc/book/pipeline/syntax/"),
        ("https://www.jenkins.io/doc/book/pipeline/index.html#section",
         "https://www.jenkins.io/doc/book/pipeline/index.html"),
        ("https://example.org/doc/page#section", "https://example.org/doc/page/"),
    ],
)
def test_normalize_documentation_links(link, expected):
    """Normalize links consistently and keep normalization idempotent."""
    assert normalize_url(link) == expected
    assert normalize_url(expected) == expected


def test_section_links_are_accepted_as_the_same_document():
    """Treat section links as one document and reject external domains."""
    base = "https://www.jenkins.io/doc/book/pipeline/syntax"
    links = [normalize_url(base + fragment) for fragment in ("#agent", "#steps", "/")]
    assert len(set(links)) == 1
    assert all(is_valid_url(link) for link in links)
    assert not is_valid_url(normalize_url("https://example.org/doc/page#section"))
