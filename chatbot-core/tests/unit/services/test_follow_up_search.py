"""Unit tests for searching follow-up questions with the earlier question."""

import asyncio
import pytest
from api.services.chat_service import (
    get_chatbot_reply,
    get_chatbot_reply_stream,
    retrieve_context,
)
from api.services.memory import ChatMemory


GIT_QUESTION = "What does the git plugin depend on?"
PASTED_LOG = "\n".join(["Started by user admin"] * 50 + ["ERROR: script returned exit code 1"])


def chat_with(*questions):
    """Build the memory of a chat in which these questions were already answered."""
    memory = ChatMemory()
    for question in questions:
        memory.chat_memory.add_user_message(question)
        memory.chat_memory.add_ai_message("It needs the git-client plugin.")
    return memory


@pytest.mark.parametrize("earlier_questions, message", [
    ([GIT_QUESTION], "And what depends on it?"),
    ([GIT_QUESTION], "What about agents?"),
    (["How do I back up Jenkins?", GIT_QUESTION], "Can I remove it?"),
    ([GIT_QUESTION, "And what depends on it?"], "Is it safe to remove?"),
    ([GIT_QUESTION], "How do I set up one?"),
    ([GIT_QUESTION], "Can I load one dynamically?"),
    ([GIT_QUESTION], "How do I configure these in a folder?"),
    ([GIT_QUESTION], "Ok, how do I install it?"),
    ([GIT_QUESTION], "If it fails, how do I restart it?"),
    ([GIT_QUESTION], "What happens if it fails?"),
])
def test_follow_up_is_searched_with_the_earlier_question(
    mock_get_session, mock_retrieve_context, mock_llm_provider, earlier_questions, message
):
    """A follow-up is searched with the last question that makes sense on its own."""
    mock_get_session.return_value = chat_with(*earlier_questions)
    mock_retrieve_context.return_value = "Context"
    mock_llm_provider.generate.return_value = "Answer"

    get_chatbot_reply("session-id", message)

    mock_retrieve_context.assert_called_once_with(f"{GIT_QUESTION}\n{message}", message)
    assert mock_llm_provider.generate.call_count == 1


@pytest.mark.parametrize("earlier_questions, message", [
    ([GIT_QUESTION], "How do I back up Jenkins?"),
    ([GIT_QUESTION], "How do I edit a commit message?"),
    ([GIT_QUESTION], "Is there a way to back up Jenkins?"),
    ([GIT_QUESTION], "How do I set up one agent?"),
    ([GIT_QUESTION], "How do I configure these plugins?"),
    ([GIT_QUESTION], "Why are there no free executors?"),
    ([GIT_QUESTION], "What happens when there are no agents?"),
    ([GIT_QUESTION], "How do users change their password?"),
    ([GIT_QUESTION], "My agent is offline, how do I reconnect it?"),
    ([GIT_QUESTION], "My agent is offline. How do I reconnect it?"),
    ([GIT_QUESTION], "How do I delete a job after it finishes?"),
    ([GIT_QUESTION], "How do I create a credential and use it in a Jenkinsfile?"),
    ([GIT_QUESTION], "How do I stop a pipeline if it runs longer than an hour?"),
    ([], "What does it do?"),
    ([GIT_QUESTION, PASTED_LOG], "How do I fix it?"),
])
def test_message_is_searched_as_typed_when_no_earlier_question_fits(
    mock_get_session, mock_retrieve_context, mock_llm_provider, earlier_questions, message
):
    """A new topic, a first message and a follow-up on a pasted log are searched as typed."""
    mock_get_session.return_value = chat_with(*earlier_questions)
    mock_retrieve_context.return_value = "Context"
    mock_llm_provider.generate.return_value = "Answer"

    get_chatbot_reply("session-id", message)

    mock_retrieve_context.assert_called_once_with(message)


def test_follow_up_finds_a_question_that_explains_its_own_it(
    mock_get_session, mock_retrieve_context, mock_llm_provider
):
    """A question like "My agent is offline, how do I reconnect it?" isn't skipped."""
    agent_question = "My agent is offline, how do I reconnect it?"
    mock_get_session.return_value = chat_with(GIT_QUESTION, agent_question)
    mock_retrieve_context.return_value = "Context"
    mock_llm_provider.generate.return_value = "Answer"

    get_chatbot_reply("session-id", "Does it need Java 17?")

    mock_retrieve_context.assert_called_once_with(
        f"{agent_question}\nDoes it need Java 17?", "Does it need Java 17?")


def test_stream_searches_a_follow_up_with_the_earlier_question(mocker, mock_llm_provider):
    """The streaming path searches a follow-up the same way."""
    mocker.patch(
        "api.services.chat_service.get_session_async",
        new=mocker.AsyncMock(return_value=chat_with(GIT_QUESTION)))
    retrieve = mocker.patch(
        "api.services.chat_service.retrieve_context", return_value="Context")

    async def fake_stream(**_kwargs):
        yield "Answer"

    mock_llm_provider.generate_stream = fake_stream

    async def collect():
        return [token async for token in get_chatbot_reply_stream("session-id", "Can I remove it?")]

    assert asyncio.run(collect()) == ["Answer"]
    retrieve.assert_called_once_with(f"{GIT_QUESTION}\nCan I remove it?", "Can I remove it?")


def test_plugin_graph_gets_only_the_new_question(mock_get_relevant_documents, mocker):
    """The docs are searched with both questions, the plugin graph only with the new one."""
    mock_get_relevant_documents.return_value = ([], None)
    graph_context = mocker.patch(
        "api.services.chat_service.build_graph_runtime_context", return_value="")

    retrieve_context(f"{GIT_QUESTION}\nCan I remove it?", "Can I remove it?")

    assert mock_get_relevant_documents.call_args[0][0] == f"{GIT_QUESTION}\nCan I remove it?"
    assert graph_context.call_args[0][0] == "Can I remove it?"
