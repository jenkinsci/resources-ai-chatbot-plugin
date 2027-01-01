"""Filter Jenkins documentation pages based on content length and link density."""

import json
import os
from bs4 import BeautifulSoup
from data.preprocessing.preprocessing_utils import(
    get_visible_text_length
)
from utils import LoggerFactory

logger_factory = LoggerFactory.instance()
logger = logger_factory.get_logger("preprocessing")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_PATH = os.path.join(SCRIPT_DIR, "..", "processed", "processed_jenkins_docs.json")
OUTPUT_PATH = os.path.join(SCRIPT_DIR, "..", "processed", "filtered_jenkins_docs.json")

MIN_VISIBLE_TEXT_LENGTH = 300
MAX_LINK_RATIO = 0.1
AVG_CHARS_PER_WORD_HEURISTIC = 7  # Heuristic for calculating text chunks from character count.

def link_ratio(content):
    """
    Computes the ratio of links to visible text chunks (roughly per word).

    Only links that lead away from the page are counted. Anchors without an
    href and "#section" links do not make a page an index page.

    Parameters:
    - content (str): Raw HTML content.

    Returns:
    - float: Ratio of links to visible text size.
    """
    soup = BeautifulSoup(content, "html.parser")
    links = [a for a in soup.find_all("a", href=True) if not a["href"].startswith("#")]
    text = soup.get_text(separator=" ", strip=True)
    text_length = max(len(text), 1)
    chunks = max(text_length / AVG_CHARS_PER_WORD_HEURISTIC, 1)

    return len(links) / chunks

def normalize_url(url):
    """
    Normalizes a URL by removing trailing slashes and 'index.html'.

    Parameters:
    - url (str): Original URL.

    Returns:
    - str: Normalized URL.
    """
    if url.endswith("index.html"):
        url = url[: -len("index.html")]

    if url.endswith("/"):
        url = url[:-1]

    return url

def normalize_url_keys(doc_dict):
    """
    Applies URL normalization to the keys of a documentation dictionary.

    Parameters:
    - doc_dict (dict): Dictionary with URLs as keys.

    Returns:
    - dict: Dictionary with normalized URLs as keys.
    """
    result = {}
    for url, content in doc_dict.items():
        normalized_url = normalize_url(url)
        if normalized_url in result:
            logger.warning("Duplicate normalized URL found: %s.", normalized_url)
        result[normalized_url] = content
    return result

def main():
    """Main entry point."""
    docs = {}

    try:
        with open(INPUT_PATH, "r", encoding='utf-8') as f:
            data = json.load(f)
            developer_docs = normalize_url_keys(data["developer_docs"])
            non_developer_docs = normalize_url_keys(data["non_developer_docs"])
            docs = developer_docs | non_developer_docs
    except (FileNotFoundError, OSError) as e:
        logger.error("File error while reading %s: %s", INPUT_PATH, e)
        return
    except json.JSONDecodeError as e:
        logger.error("JSON decode error in %s: %s", INPUT_PATH, e)
        return

    cleaned_docs = {}
    urls_removed_count = 0
    for url, content in docs.items():
        # Special rule: always keep pages from '/extensions/', as they are
        # considered important index pages that might otherwise be filtered out.
        if 'extensions' in url:
            cleaned_docs[url] = content
            continue

        is_too_short = get_visible_text_length(content) < MIN_VISIBLE_TEXT_LENGTH
        has_high_link_ratio = link_ratio(content) > MAX_LINK_RATIO

        if is_too_short or has_high_link_ratio:
            reasons = []
            if is_too_short:
                reasons.append(f"text length < {MIN_VISIBLE_TEXT_LENGTH}")
            if has_high_link_ratio:
                reasons.append(f"link ratio > {MAX_LINK_RATIO}")
            logger.info("Filtering url %s (reason: %s).", url, " and ".join(reasons))
            urls_removed_count += 1
        else:
            cleaned_docs[url] = content

    logger.info('Filtered out %d urls.', urls_removed_count)
    logger.info("Cleaned docs contain %d pages after filtering.", len(cleaned_docs))

    try:
        with open(OUTPUT_PATH, "w", encoding='utf-8') as f:
            json.dump(cleaned_docs, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("File error while writing %s: %s", OUTPUT_PATH, e)
        return


if __name__ == "__main__":
    main()
