"""Chat service layer responsible for processing the requests forwarded by the controller."""

import ast
import asyncio
import json
import re
import inspect
from typing import AsyncGenerator, List, Optional, Tuple

from api.config.loader import CONFIG
from api.models.embedding_model import EMBEDDING_MODEL
from api.models.llama_cpp_provider import llm_provider
from api.models.llm_provider import LLMProvider
from api.models.provider_manager import build_provider_manager, get_current_provider
from api.models.schemas import ChatResponse, QueryType, try_str_to_query_type, FileAttachment
from api.prompts.prompt_builder import build_prompt
from api.prompts.prompts import (
    CONTEXT_RELEVANCE_PROMPT,
    QUERY_CLASSIFIER_PROMPT,
    RETRIEVER_AGENT_PROMPT,
    SPLIT_QUERY_PROMPT,
    LOG_SUMMARY_PROMPT,
)

from api.services.memory import get_session, get_session_async
from api.services.file_service import MAX_TEXT_CONTENT_LENGTH, format_file_context
from api.tools.log_parser import (
    extract_relevant_log_lines,
    is_pasted_build_log,
    shorten_log,
)
from api.tools.sanitizer import sanitize_logs
from api.tools.tools import TOOL_REGISTRY
from api.tools.utils import (
    get_default_tools_call,
    add_plugin_name,
    make_placeholder_replacer,
    validate_tool_calls,
)
try:
    from rag.graph.runtime_context import build_graph_runtime_context
except ImportError:
    build_graph_runtime_context = None

from rag.retriever.retrieve import get_relevant_documents
from utils import LoggerFactory

logger = LoggerFactory.instance().get_logger("api")
llm_config = CONFIG["llm"]
retrieval_config = CONFIG["retrieval"]
provider_manager = build_provider_manager(llm_provider)
# A search query generated from a build log names an error, so it is short.
# The log that feeds the prompt is untrusted, so a longer reply is not used.
MAX_LOG_SEARCH_QUERY_CHARS = 500
# The "Analyze Build Failure" action attaches its log excerpt under this name
# (see frontend/src/components/Chatbot.tsx).
BUILD_LOG_FILENAME = "jenkins-build.log"
CODE_BLOCK_PLACEHOLDER_PATTERN = r"\[\[(?:CODE_BLOCK|CODE_SNIPPET)_(\d+)\]\]"
SOURCE_TOP_K_CONFIG_KEYS = {
    "plugins": "top_k_plugins",
    "docs": "top_k_docs",
    "discourse": "top_k_discourse",
}
FOLLOW_UP_WORDS = {"it", "they", "them", "afterwards"}
# These only point back when no noun follows: "set up one", but not "set up one agent"
WORDS_BEFORE_NOUN = {"one", "ones", "these", "those", "there"}
WORDS_THAT_ARE_NO_NOUN = {
    "", ".", ",", "?", "!", "in", "on", "for", "from", "with", "without",
    "is", "are", "and", "or", "if", "when", "again", "instead", "too",
}
# These neither point back nor name a topic, like in "What happens if it fails?"
EMPTY_PHRASES = re.compile(
    r"\b(?:is there|are there|there is|there are|is it possible|what happens"
    r"|what (?:can|should|do) i do|how (?:can|do) i (?:check|know|see|tell|test))\b")
# Starts a new part of a message: "My agent is offline, how do I reconnect it?"
NEW_PART = re.compile(
    r"[,.;:?!]\s|\b(?:and|then|when|if|after|before|while|once|until|unless|so|but|because)\b")
MAX_QUESTION_CHARS = 500

def _sanitize_log_payload(payload: object) -> str:
    """
    Convert payloads to strings and redact common secrets before logging them.
    """
    if payload is None:
        return ""

    return sanitize_logs(str(payload))


def prepare_log_context(log_text: str) -> str:
    """
    Extract and sanitize relevant build-log lines for display and diagnosis.

    Args:
        log_text (str): Raw Jenkins build log text.

    Returns:
        str: Sanitized relevant log excerpt, or an empty string.
    """
    if not log_text or not log_text.strip():
        return ""

    relevant_log = extract_relevant_log_lines(log_text)
    if len(relevant_log) > MAX_TEXT_CONTENT_LENGTH:
        relevant_log = shorten_log(log_text, MAX_TEXT_CONTENT_LENGTH)
    sanitized_log = sanitize_logs(relevant_log)
    logger.info(
        "Prepared build log context: raw=%d chars, sanitized excerpt=%d chars",
        len(log_text),
        len(sanitized_log),
    )
    return sanitized_log


def get_chatbot_reply(
    session_id: str,
    user_input: str,
    files: Optional[List[FileAttachment]] = None
) -> ChatResponse:
    """
    Main chatbot entry point. Retrieves context, constructs a prompt with memory,
    and generates an LLM response. Also updates the memory with the latest exchange,
    unless generation failed.

    Args:
        session_id (str): The unique ID for the chat session.
        user_input (str): The latest user message.
        files (Optional[List[FileAttachment]]): Optional list of file attachments.

    Returns:
        ChatResponse: The generated assistant response.
    """
    logger.info("New message from session '%s'", session_id)
    logger.debug("Handling the user query: %s",
                 _sanitize_log_payload(user_input))

    memory = get_session(session_id)
    if memory is None:
        raise RuntimeError(
            f"Session '{session_id}' not found in the memory store.")

    context = _retrieve_context_for(user_input, files, memory)
    logger.debug("Context retrieved: %s", _sanitize_log_payload(context))

    # Process file context if files are provided
    context = _process_file_context(context, files)

    prompt = build_prompt(user_input, context, memory)

    logger.debug("Generating answer with prompt: %s",
                 _sanitize_log_payload(prompt))
    reply, succeeded = _generate_answer_with_status(prompt)
    if not succeeded:
        logger.warning(
            "Skipping memory update for session '%s' after LLM failure", session_id)
        return ChatResponse(reply=reply)

    # Format user message with file info for memory
    user_message = _format_user_message_for_memory(user_input, files)

    memory.chat_memory.add_user_message(user_message)
    memory.chat_memory.add_ai_message(reply)

    return ChatResponse(reply=reply)


def _process_file_context(context: str, files: Optional[List[FileAttachment]]) -> str:
    """
    Helper function to process uploaded files and append them to the context.
    """
    if not files:
        return context

    logger.info("Processing %d uploaded file(s)", len(files))
    file_dicts = [file.model_dump() for file in files]
    file_context = format_file_context(file_dicts)

    if file_context:
        logger.info("File context added: %d characters", len(file_context))
        return f"{context}\n\n[User Uploaded Files]\n{file_context}"

    return context


def _format_user_message_for_memory(user_input: str, files: Optional[List[FileAttachment]]) -> str:
    """
    Helper function to format the user message for memory storage,
    appending the names of attached files.
    """
    if not files:
        return user_input

    file_names = [f.filename for f in files]
    return f"{user_input}\n[Attached files: {', '.join(file_names)}]"


def get_chatbot_reply_new_architecture(
        session_id: str,
        user_input: str) -> ChatResponse:
    """
    Main chatbot entry point. Retrieves context, constructs a prompt with memory,
    and generates an LLM response. Also updates the memory with the latest exchange.

    Args:
        session_id (str): The unique ID for the chat session.
        user_input (str): The latest user message.

    Returns:
        ChatResponse: The generated assistant response.
    """
    logger.info("New message from session '%s'", session_id)
    logger.debug("Handling the user query: %s",
                 _sanitize_log_payload(user_input))

    memory = get_session(session_id)
    if memory is None:
        raise RuntimeError(
            f"Session '{session_id}' not found in the memory store.")

    query_type = _get_query_type(user_input)

    logger.info("The provided user query is of type %s.", query_type)

    reply = _handle_query_type(user_input, query_type, memory)

    memory.chat_memory.add_user_message(user_input)
    memory.chat_memory.add_ai_message(reply)

    return ChatResponse(reply=reply)


def _get_query_type(query: str) -> QueryType:
    """
    Gets the query type that can be either 'SIMPLE', if it contains one task, or
    'MULTI' if it contains 2 or more sub-queries inside. In case the LLM produces
    a not valid output it sets by default to MULTI, since in case it of a false
    positive it won't split up the query.

    Args:
        query (str): The user query.

    Returns:
        QueryType: the query type, either 'SIMPLE' or 'MULTI'
    """
    prompt = QUERY_CLASSIFIER_PROMPT.format(user_query=query)
    response = generate_answer(
        prompt, llm_config["max_tokens_query_classifier"])
    query_type = _extract_query_type(response)

    return try_str_to_query_type(query_type, logger)


def _handle_query_type(query: str, query_type: QueryType, memory) -> str:
    """
    Handles the query generation based on the query type. If SIMPLE it will call
    the simple pipeline, otherwise it will decompose into many queries and
    call the simple pipeline for each one.

    Args:
        query (str): The user query.
        query_type (QueryType): The query type('SIMPLE' or 'MULTI').
        memory: The conversational memory of the involved chat.

    Returns:
        str: The final reply of the chatbot.
    """
    if query_type == QueryType.MULTI:
        sub_queries = _get_sub_queries(query)

        answers = []
        for sub_query in sub_queries:
            logger.debug("Handling sub-query: %s.",
                         _sanitize_log_payload(sub_query))
            answers.append(_get_reply_simple_query_pipeline(sub_query, memory))

        reply = _assemble_response(answers)
        logger.debug("Final response: %s", _sanitize_log_payload(reply))
    else:
        reply = _get_reply_simple_query_pipeline(query, memory)

    return reply


def _get_sub_queries(query: str) -> List[str]:
    """
    Splits a complex user query into a list of single-task sub-queries.

    Args:
        query (str): The original user query.

    Returns:
        List[str]: A list of sub-queries.
    """
    prompt = SPLIT_QUERY_PROMPT.format(user_query=query)

    queries_string = generate_answer(prompt, max_tokens=len(query) * 2)

    try:
        queries = ast.literal_eval(queries_string)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        logger.warning(
            "Error in parsing sub-queries. Falling back to single query mode.")
        logger.debug("Failed sub-query payload: %s",
                     _sanitize_log_payload(queries_string))
        queries = [query]

    queries = [q.strip() for q in queries]

    return queries


def _assemble_response(answers: List[str]):
    """
    Joins multiple answers into a single formatted response.

    Args:
        answers (List[str]): A list of answer strings.

    Returns:
        str: A single string containing all answers separated by line breaks.
    """
    return "\n\n".join(answer for answer in answers)


def _get_reply_simple_query_pipeline(query: str, memory) -> str:
    """
    Executes the pipeline to answer a simple query using retrieval and generation.

    Args:
        query (str): The user query to answer.
        memory: Memory context used in prompt construction.

    Returns:
        str: The generated answer or a fallback message if relevance is too low.
    """
    iterations, relevance = -1, 0
    while iterations < retrieval_config["max_reformulate_iterations"] and relevance != 1:
        tool_calls = _get_agent_tool_calls(query)

        retrieved_context = _execute_search_tools(tool_calls)

        logger.debug("Retrieved context: %s",
                     _sanitize_log_payload(retrieved_context))

        relevance = _get_query_context_relevance(query, retrieved_context)
        logger.info("Query context relevance %s", relevance)
        iterations += 1

    if relevance != 1:
        return f"Unfortunately we are not able to respond to your question about {query}."

    prompt = build_prompt(query, retrieved_context, memory)

    return generate_answer(prompt)


def _get_agent_tool_calls(query: str):
    """
    Uses a prompt to determine which tools should be used for information retrieval.

    Args:
        query (str): The user query.

    Returns:
        Any: A parsed representation of tool calls, validated or defaulted.
    """
    retriever_agent_prompt = RETRIEVER_AGENT_PROMPT.format(user_query=query)

    tool_calls = generate_answer(
        retriever_agent_prompt, llm_config["max_tokens_retriever_agent"] + (len(query) * 3))

    logger.debug("Tool calls: %s", _sanitize_log_payload(tool_calls))
    try:
        tool_calls_parsed = json.loads(tool_calls)
        if not validate_tool_calls(tool_calls_parsed, logger):
            logger.warning("Tool calls are not respecting the signatures."
                           "Going for the default config")
            tool_calls_parsed = get_default_tools_call(query)
    except json.JSONDecodeError:
        logger.warning("Invalid JSON syntax in the tools output.")
        logger.debug("Raw tool calls payload: %s",
                     _sanitize_log_payload(tool_calls))
        logger.warning("Calling all the search tools with default settings.")
        tool_calls_parsed = get_default_tools_call(query)
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        logger.warning(
            "JSON structure or value error(%s %s) in the tools output.",
            type(e).__name__,
            e)
        logger.debug("Raw tool calls payload: %s",
                     _sanitize_log_payload(tool_calls))
        logger.warning("Calling all the search tools with default settings.")
        tool_calls_parsed = get_default_tools_call(query)

    return tool_calls_parsed


def _execute_search_tools(tool_calls) -> str:
    """
    Executes the tool calls to retrieve relevant context information.

    Args:
        tool_calls: A list of tool call specifications with tool names and parameters.

    Returns:
        str: Combined output from all retrieval tools.
    """
    retrieved_results = []
    for call in tool_calls:
        tool_name = call.get("tool")
        params = call.get("params") or {}

        tool_fn = TOOL_REGISTRY.get(tool_name)

        if tool_fn is None:
            logger.warning("Unknown tool '%s' — skipping.", tool_name)
            continue

        # Check if the tool actually expects a logger before injecting it
        if "logger" in inspect.signature(tool_fn).parameters:
            params.setdefault("logger", logger)

        result = tool_fn(**params)
        retrieved_results.append({
            "tool": tool_name,
            "output": result
        })

    return "\n\n".join(
        f"[Result of the search tool {res['tool']}]:\n{res.get('output', '')}".strip(
        )
        for res in retrieved_results
    )


def _get_query_context_relevance(query: str, context: str) -> int:
    """
    Returns the relevance of the retrieved context to the original query.

    Args:
        query (str): The user query.
        context (str): The retrieved context.

    Returns:
        int: A relevance score (1 for relevant, 0 for not relevant).
    """
    prompt = CONTEXT_RELEVANCE_PROMPT.format(query=query, context=context)

    output = generate_answer(
        prompt, llm_config["max_tokens_query_context_relevance"])

    relevance_score = _extract_relevance_score(output)

    return relevance_score


# pylint: disable=duplicate-code
def retrieve_context(user_input: str, graph_question: Optional[str] = None) -> str:
    """
    Retrieves the most relevant document chunks for a user query across every
    configured source (plugins, jenkins docs, community threads, ...) and
    reconstructs them by replacing placeholder tokens with actual code blocks.

    Args:
        user_input (str): The input query string.
        graph_question (Optional[str]): The question for the plugin graph, if it
            differs from user_input.

    Returns:
        str: Combined, reconstructed context text. Returns retrieval_config["empty_context_message"]
        if any context have been retrieved.
    """
    # Dev mode: bypass RAG when indices are not built
    if CONFIG.get("dev_mode", False):
        logger.info(
            "Dev mode enabled - skipping RAG retrieval. Build indices to enable full RAG.")
        return "Dev mode: RAG indices not built. This is a placeholder context for testing."

    # Pull the same set of sources the new-architecture tools use.
    tool_names = CONFIG.get("tool_names")
    if not isinstance(tool_names, dict) or not tool_names:
        raise ValueError("tool_names missing from config")

    source_names = list(tool_names.values())

    context_texts = []
    for source_name in source_names:
        top_k_config_key = SOURCE_TOP_K_CONFIG_KEYS.get(
            source_name, "top_k")
        top_k = retrieval_config[top_k_config_key]
        data_retrieved, _ = get_relevant_documents(
            user_input,
            EMBEDDING_MODEL,
            logger=logger,
            source_name=source_name,
            top_k=top_k,
        )
        if not data_retrieved:
            logger.info("No relevant chunks from source '%s'.", source_name)
            continue

        for item in data_retrieved:
            item_id = item.get("id", "")
            if not item_id:
                logger.warning(
                    "Id of retrieved context not found in source '%s'. Skipping element.",
                    source_name,
                )
                continue
            text = item.get("chunk_text", "")
            if not text:
                logger.warning(
                    "Text of chunk with ID %s (source '%s') is missing",
                    item_id, source_name,
                )
                continue

            code_iter = iter(item.get("code_blocks", []))
            replace = make_placeholder_replacer(code_iter, item_id, logger)
            text = re.sub(CODE_BLOCK_PLACEHOLDER_PATTERN, replace, text)
            text = add_plugin_name(item, text)
            context_texts.append(f"[Source: {source_name}]\n{text}")

    if build_graph_runtime_context is None:
        logger.warning("GraphRAG is unavailable; using semantic retrieval only.")
    else:
        graph_context = build_graph_runtime_context(graph_question or user_input, logger)
        if graph_context:
            context_texts.append(graph_context)

    if not context_texts:
        logger.warning(retrieval_config["empty_context_message"])
        return retrieval_config["empty_context_message"]

    return "\n\n".join(context_texts)


def generate_answer(prompt: str, max_tokens: Optional[int] = None) -> str:
    """
    Generates a completion from the language model for the given prompt.

    Args:
        prompt (str): The full prompt to send to the LLM.

    Returns:
        str: The model's generated text response, or a fallback message on failure.
    """
    reply, _ = _generate_answer_with_status(prompt, max_tokens)
    return reply


def _generate_answer_with_status(
        prompt: str, max_tokens: Optional[int] = None) -> Tuple[str, bool]:
    """
    Same as generate_answer, but also reports whether generation succeeded.

    Returns:
        Tuple[str, bool]: The reply (or fallback message) and True if the
        provider produced it, False if a fallback message was returned.
    """
    provider = get_current_provider() or llm_provider
    if provider is None:
        logger.warning(
            "LLM provider not available - returning fallback response")
        return "LLM is not available. Please install llama-cpp-python and configure a model.", False
    try:
        sanitized_prompt = sanitize_logs(prompt)
        target_tokens = max_tokens or llm_config["max_tokens"]
        if isinstance(provider, LLMProvider):
            return provider.generate_with_status(
                prompt=sanitized_prompt,
                max_tokens=target_tokens)
        return provider.generate(
            prompt=sanitized_prompt,
            max_tokens=target_tokens), True
    except (ImportError, AttributeError) as e:
        logger.error("LLM provider unavailable: %s", e)
        return "LLM is not available. Please install llama-cpp-python and configure a model.", False
    except (ValueError, RuntimeError) as exc:
        logger.error("LLM generation failed: %s",
                     _sanitize_log_payload(repr(exc)))
        logger.debug("Failed prompt payload: %s",
                     _sanitize_log_payload(prompt))
        return "Sorry, I'm having trouble generating a response right now.", False
    except Exception as exc:  # pylint: disable=broad-except
        logger.error(
            "Unexpected error during LLM generation: %s",
            _sanitize_log_payload(repr(exc))
        )
        logger.debug("Failed prompt payload: %s",
                     _sanitize_log_payload(prompt))
        return "Sorry, an unexpected error occurred. Please contact support.", False


async def generate_answer_stream(
        prompt: str,
        max_tokens: Optional[int] = None) -> AsyncGenerator[Tuple[str, bool], None]:
    """
    Generate streaming completion from LLM.
    Args:
        prompt: Full prompt for the model
        max_tokens: Token generation limit
    Yields:
        Tuple[str, bool]: A token and True, or a fallback message and False
        if generation failed. Nothing is yielded after a fallback message.
    """
    provider = get_current_provider() or llm_provider
    if provider is None:
        logger.warning(
            "LLM provider not available - returning fallback response")
        yield "LLM is not available. Please install llama-cpp-python and configure a model.", False
        return
    try:
        sanitized_prompt = sanitize_logs(prompt)
        target_tokens = max_tokens or llm_config["max_tokens"]
        if isinstance(provider, LLMProvider):
            async for token, ok in provider.generate_stream_with_status(
                prompt=sanitized_prompt,
                max_tokens=target_tokens
            ):
                yield token, ok
            return
        async for token in provider.generate_stream(
            prompt=sanitized_prompt,
            max_tokens=target_tokens
        ):
            yield token, True
    except (ImportError, AttributeError) as e:
        logger.error("LLM provider unavailable: %s", e)
        yield "LLM is not available. Please install llama-cpp-python and configure a model.", False
    except (ValueError, RuntimeError) as exc:
        logger.error("LLM streaming generation failed: %r", exc, exc_info=True)
        yield "Sorry, I'm having trouble generating a response right now.", False
    except Exception:  # pylint: disable=broad-except
        logger.exception("Unexpected error during LLM streaming generation")
        yield "Sorry, an unexpected error occurred. Please contact support.", False


async def get_chatbot_reply_stream(
        session_id: str,
        user_input: str,
) -> AsyncGenerator[str, None]:
    """
    Streaming version of get_chatbot_reply for WebSocket clients.

    Args:
        session_id: Unique session identifier
        user_input: User's message

    Yields:
        str: Individual tokens from LLM response
    """
    logger.info("Streaming message from session '%s'", session_id)
    logger.debug("Handling user query: %s", _sanitize_log_payload(user_input))

    memory = await get_session_async(session_id)

    if memory is None:
        raise RuntimeError(
            f"Session '{session_id}' not found in memory store.")

    # Building the query for a pasted log makes a blocking LLM call, so it
    # runs with the retrieval in a worker thread, off the event loop.
    context = await asyncio.to_thread(_retrieve_context_for, user_input, None, memory)
    logger.debug("Context retrieved: %s", _sanitize_log_payload(context))

    prompt = build_prompt(user_input, context, memory)
    logger.debug(
        "Generating streaming answer with prompt: %s",
        _sanitize_log_payload(prompt)
    )

    full_reply = ""
    succeeded = True
    async for token, ok in generate_answer_stream(prompt):
        succeeded = succeeded and ok
        full_reply += token
        yield token

    if not succeeded:
        logger.warning(
            "Skipping memory update for session '%s' after LLM failure", session_id)
        return

    memory.chat_memory.add_user_message(user_input)
    memory.chat_memory.add_ai_message(full_reply)


def _extract_query_type(response: str) -> str:
    """
    Extracts 'SIMPLE' or 'MULTI' from the response if present, else returns an empty string.
    The search is case-insensitive, and the result is returned in uppercase.
    """
    match = re.search(r"\b(SIMPLE|MULTI)\b", response, re.IGNORECASE)
    if match:
        return match.group(1).upper()

    return ""


def _extract_relevance_score(response: str) -> int:
    """
    Extracts relevance score (0 or 1) from a response labeled with 'Label: N'; defaults to 0.
    The search is case-insensitive.

    Args:
        response (str): The LLM output containing a 'Label: N' pattern.

    Returns:
        int: 1 if the response is relevant, 0 otherwise.
    """
    match = re.search(r"Label:\s*([01])", response, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return 0


def _generate_search_query_from_logs(log_text: str) -> str:
    """
    Uses the LLM to extract a concise error signature from the logs
    to use as a search query for the vector database.
    """
    prompt = LOG_SUMMARY_PROMPT.format(log_data=log_text)
    search_query, succeeded = _generate_answer_with_status(prompt)
    if not succeeded:
        return ""

    return search_query.strip()


def _is_follow_up(message: str) -> bool:
    """Tell whether a short message points back to an earlier question."""
    if len(message) > MAX_QUESTION_CHARS:
        return False

    text = EMPTY_PHRASES.sub("", message.lower())
    if text.startswith(("and ", "what about ", "how about ")):
        return True

    # Only the first part counts, because "it" in a later part mostly means something
    # from the same message. Short starts like "Ok," are skipped.
    parts = [part for part in NEW_PART.split(text) if len(part.split()) > 1]
    words = re.findall(r"\w+|[^\w\s]", parts[0] if parts else text)
    for word, next_word in zip(words, words[1:] + [""]):
        if word in FOLLOW_UP_WORDS:
            return True
        no_noun_follows = next_word in WORDS_THAT_ARE_NO_NOUN or next_word.endswith("ly")
        if word in WORDS_BEFORE_NOUN and no_noun_follows:
            return True

    return False


def _find_earlier_question(memory) -> str:
    """Get the user's last question that makes sense on its own."""
    for message in reversed(memory.chat_memory.messages):
        if message.type == "human" and not _is_follow_up(message.content):
            if len(message.content) > MAX_QUESTION_CHARS:
                return ""
            return message.content

    return ""


def _retrieve_context_for(
        user_input: str, files: Optional[List[FileAttachment]], memory) -> str:
    """
    Retrieve context for a message, searching a build log by a short query
    and a follow-up together with the question it points back to.
    """
    query = _build_retrieval_query(user_input, files)
    if query == user_input and _is_follow_up(user_input):
        earlier_question = _find_earlier_question(memory)
        if earlier_question:
            return retrieve_context(f"{earlier_question}\n{user_input}", user_input)

    return retrieve_context(query)


def _find_build_log(user_input: str, files: Optional[List[FileAttachment]]) -> str:
    """
    Get the build log of a message, or an empty string if it has none.

    The log is pasted into the message, or attached as a file by the
    "Analyze Build Failure" action.
    """
    if is_pasted_build_log(user_input):
        return user_input

    return next(
        (file.content for file in files or [] if file.filename == BUILD_LOG_FILENAME), "")


def _build_retrieval_query(
        user_input: str, files: Optional[List[FileAttachment]] = None) -> str:
    """
    Pick the text used for vector search.

    A build log is reduced to its sanitized error lines and turned
    into a short search query, because thousands of log lines retrieve
    unrelated documents. Any other message, or a log for which no query
    could be generated or the query is too long, is searched as typed.
    The prompt still gets the user's full message and the attached files.
    """
    build_log = _find_build_log(user_input, files)
    if not build_log:
        return user_input

    log_context = prepare_log_context(build_log)
    if not log_context:
        return user_input

    search_query = _generate_search_query_from_logs(log_context)
    if not search_query:
        logger.warning("Could not build a search query from the build log; "
                       "searching the message instead")
        return user_input

    if len(search_query) > MAX_LOG_SEARCH_QUERY_CHARS:
        logger.warning("The search query built from the build log has %d chars "
                       "(limit %d); searching the message instead",
                       len(search_query), MAX_LOG_SEARCH_QUERY_CHARS)
        return user_input

    logger.info("Using a %d-char search query for a %d-char build log",
                len(search_query), len(build_log))
    return search_query
