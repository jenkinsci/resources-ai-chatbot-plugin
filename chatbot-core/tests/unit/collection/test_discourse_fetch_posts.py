"""Tests for collecting raw posts from Discourse topics."""

from unittest.mock import Mock, call, patch

from data.collection.discourse_fetch_posts import BASE_URL, process_topics


def _topic_response(posts):
    response = Mock()
    response.json.return_value = {"post_stream": posts}
    return response


@patch("data.collection.discourse_fetch_posts.requests.get")
def test_process_topics_keeps_later_replies_in_topic_order(mock_get):
    """A solution on a later page must be included in the indexed thread."""
    topic_url = f"{BASE_URL}/t/123"
    post_ids = list(range(100, 142))
    posts = [{"id": post_id, "raw": f"Post {post_id}"} for post_id in post_ids]
    posts[30]["raw"] = "Accepted solution"
    posts_by_id = {post["id"]: post for post in posts}

    def get_topic_page(url, params=None, **_kwargs):
        if url == f"{topic_url}.json":
            return _topic_response({"posts": posts[:20], "stream": post_ids})
        if url == f"{topic_url}/posts.json":
            requested_ids = params["post_ids[]"]
            batch = [posts_by_id[post_id] for post_id in reversed(requested_ids)]
            return _topic_response({"posts": batch})
        post_id = int(url.rsplit("/", maxsplit=1)[-1].removesuffix(".json"))
        response = Mock()
        response.json.return_value = posts_by_id[post_id]
        return response

    mock_get.side_effect = get_topic_page

    assert process_topics([{"id": 123, "title": "A long thread"}]) == [
        {"topic_id": 123, "title": "A long thread", "posts": [post["raw"] for post in posts]}
    ]
    assert mock_get.call_args_list == [
        call(f"{topic_url}.json", params={"include_raw": "true"}, timeout=10),
        call(
            f"{topic_url}/posts.json",
            params={"include_raw": "true", "post_ids[]": post_ids[20:40]},
            timeout=30,
        ),
        call(
            f"{topic_url}/posts.json",
            params={"include_raw": "true", "post_ids[]": post_ids[40:]},
            timeout=30,
        ),
    ]


@patch("data.collection.discourse_fetch_posts.requests.get")
def test_process_topics_uses_single_response_for_short_topics(mock_get):
    """A topic with every post in the initial response needs no extra requests."""
    mock_get.return_value = _topic_response({
        "stream": [101, 103],
        "posts": [{"id": 101, "raw": "Question"}, {"id": 103, "raw": "Answer"}],
    })

    assert process_topics([{"id": 123, "title": "A short thread"}]) == [
        {"topic_id": 123, "title": "A short thread", "posts": ["Question", "Answer"]}
    ]
    assert mock_get.call_count == 1
