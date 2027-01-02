"""Module to fetch posts from Jenkins Discourse topics."""
import json
import os

import requests
from tenacity import retry, wait_exponential, stop_after_attempt

from utils import LoggerFactory

logger_factory = LoggerFactory.instance()
logger = logger_factory.get_logger("collection")

BASE_URL = "https://community.jenkins.io"
POST_BATCH_SIZE = 20
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FILE_NAME = os.path.join(SCRIPT_DIR, "..", "raw", "topics_with_posts.json")
FILTERED_TOPICS_PATH = os.path.join(
    SCRIPT_DIR, "..", "raw", "filtered_discourse_topics.json")


@retry(wait=wait_exponential(multiplier=1, min=2, max=10), stop=stop_after_attempt(5), reraise=True)
def _get_json(url, *, params, timeout):
    """Read a JSON response, retrying individual requests."""
    response = requests.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


def fetch_topic_posts(topic_id):
    """Fetch the raw Markdown for every available post in topic order."""
    topic_url = f"{BASE_URL}/t/{topic_id}"
    topic_data = _get_json(f"{topic_url}.json", params={"include_raw": "true"}, timeout=10)
    post_stream = topic_data["post_stream"]
    posts_by_id = {post["id"]: post.get("raw", "") for post in post_stream["posts"]}
    post_ids = post_stream["stream"]
    missing_ids = [post_id for post_id in post_ids if post_id not in posts_by_id]

    for start in range(0, len(missing_ids), POST_BATCH_SIZE):
        batch = missing_ids[start:start + POST_BATCH_SIZE]
        page = _get_json(
            f"{topic_url}/posts.json",
            params={"include_raw": "true", "post_ids[]": batch},
            timeout=30,
        )
        for post in page["post_stream"]["posts"]:
            posts_by_id[post["id"]] = post.get("raw", "")

    return [posts_by_id[post_id] for post_id in post_ids if post_id in posts_by_id]


def process_topics(topics):
    """Process each topic to fetch posts and save the data structure."""
    result = []

    for idx, topic in enumerate(topics):
        topic_id = topic["id"]
        logger.info("Processing topicId: %d... Progress at %.2f%%",
                    topic_id,
                    (idx / len(topics)) * 100
                    )
        try:
            posts_content = fetch_topic_posts(topic_id)

            result.append({
                "topic_id": topic_id,
                "title": topic["title"],
                "posts": posts_content
            })
        except requests.HTTPError as e:
            logger.error("Error fetching topic %d: %s", topic_id, e)

    return result


def main():
    """Main entry point."""
    topics = []
    with open(FILTERED_TOPICS_PATH, "r", encoding="utf-8") as f:
        topics = json.load(f)

    data = process_topics(topics)

    with open(FILE_NAME, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)
    logger.info("Data saved to %s", FILE_NAME)


if __name__ == "__main__":
    main()
