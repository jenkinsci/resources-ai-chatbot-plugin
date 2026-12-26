"""
Generate response entries for responses.json.

This runner reads questions from the golden dataset and writes response entries.
Retrieval is routed through the production chat service search tool executor so
the eval dataset uses the same retrievers as the chatbot.

The runner intentionally skips chat_service._get_agent_tool_calls(). That helper
uses the local chat LLM to choose tools and produce tool parameters. For this
eval dataset, the runner directly executes all configured retrieval tools with
the input question. In normal mode it then generates actual_output from the
retrieved context with local Ollama.
"""

import argparse
from dataclasses import dataclass
from importlib import import_module
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib import request
from urllib.error import HTTPError, URLError

# Default dataset paths for eval generation.
CORE_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EVAL_CONFIG = CORE_ROOT / "tests/eval/config.json"
DEFAULT_GOLDEN_DATASET = CORE_ROOT / "tests/eval/datasets/golden_dataset.json"
DEFAULT_RESPONSES = CORE_ROOT / "tests/eval/datasets/responses.json"
DEFAULT_OLLAMA_URL = "http://localhost:11434"

if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

# Use test configuration to avoid local LLM initialization.
os.environ.setdefault("PYTEST_VERSION", "eval-runner")

logger = logging.getLogger("eval-generate-responses")


def configure_logging() -> None:
    """
    Configure runner logs for live GitHub Actions output.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
        stream=sys.stdout,
    )


def load_retrieval_context_validator() -> Any:
    """
    Load the shared retrieval-context validator in both local and CI contexts.

    Returns:
        Any: Callable retrieval-context validation helper.
    """
    try:
        module = import_module("runners.validate_responses")
    except ModuleNotFoundError:
        module = import_module("tests.eval.runners.validate_responses")
    return module.has_valid_retrieval_context


has_valid_retrieval_context = load_retrieval_context_validator()


def load_eval_config(path: Path = DEFAULT_EVAL_CONFIG) -> dict[str, Any]:
    """
    Load the eval pipeline configuration used by local runs and CI.

    Args:
        path (Path): Path to the eval configuration JSON file.

    Returns:
        dict[str, Any]: Parsed eval configuration.
    """
    return json.loads(path.read_text(encoding="utf-8"))

def build_default_settings(config: dict[str, Any]) -> dict[str, Any]:
    """
    Build CLI default values from the eval config file.

    Args:
        config (dict[str, Any]): Parsed eval configuration.

    Returns:
        dict[str, Any]: CLI defaults derived from config.json.
    """
    return {
        "response_model": str(config["response_model"]),
        "max_tokens": int(config["response_max_tokens"]),
        "num_ctx": int(config["response_num_ctx"]),
        "temperature": float(config["response_temperature"]),
        "request_timeout": float(config.get("response_request_timeout", 300.0)),
        "prompt_profile": str(config.get("response_prompt_profile", "production")),
        "keep_alive": str(config.get("response_keep_alive", "60m")),
        "warm_prompt_cache": bool(config.get("warm_prompt_cache", False)),
    }


@dataclass(frozen=True)
class OllamaRuntimeConfig:
    """
    Ollama server runtime settings.

    Args:
        ollama_url (str): Ollama base URL.
        keep_alive (str): Ollama keep_alive setting for the response model.
    """

    ollama_url: str
    keep_alive: str = "60m"


@dataclass(frozen=True)
class GenerationConfig:
    """
    Output-generation settings.

    Args:
        response_model (str): Ollama model for output generation.
        runtime (OllamaRuntimeConfig): Ollama server runtime settings.
        max_tokens (int): Maximum generated tokens per response.
        num_ctx (int): Ollama context window size.
        temperature (float): Sampling temperature.
        request_timeout (float): HTTP request timeout in seconds.
        prompt_profile (str): Prompt profile used for answer generation.
    """

    response_model: str
    runtime: OllamaRuntimeConfig
    max_tokens: int = 256
    num_ctx: int = 16384
    temperature: float = 0.1
    request_timeout: float = 300.0
    prompt_profile: str = "production"


def load_json_list(path: Path) -> list[dict[str, Any]]:
    """
    Load a JSON file containing a list of objects.

    Args:
        path (Path): Path to the JSON file.

    Returns:
        list[dict[str, Any]]: Parsed JSON records.
    """
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def write_json_list(path: Path, data: list[dict[str, Any]]) -> None:
    """
    Write a list of objects to a JSON file.

    Args:
        path (Path): Path where the JSON file should be written.
        data (list[dict[str, Any]]): JSON-serializable records to write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_seed_records(golden_dataset: Path) -> list[dict[str, str]]:
    """
    Load eval question IDs, inputs and optional plugin names from the golden dataset.

    Args:
        golden_dataset (Path): Path to the golden dataset JSON file.

    Returns:
        list[dict[str, str]]: Retrieval inputs for each evaluation case.
    """
    records = []
    for item in load_json_list(golden_dataset):
        metadata = item["additional_metadata"]
        seed = {"id": metadata["id"], "input": item["input"]}
        plugin_name = metadata.get("plugin_name")
        if plugin_name is not None:
            if not isinstance(plugin_name, str) or not plugin_name.strip():
                raise ValueError(f"{seed['id']}: plugin_name must be a non-empty string")
            seed["plugin_name"] = plugin_name.strip()
        records.append(seed)
    return records


def retrieve_context_from_tools(question: str, plugin_name: str | None = None) -> list[str]:
    """
    Retrieve context through the production search tool executor.

    The production chatbot first calls chat_service._get_agent_tool_calls() to
    let the local LLM decide which tools to call. This eval runner skips that
    planning step and executes every configured retrieval tool directly because
    it only needs retrieval_context, not an LLM-planned answer.

    Args:
        question (str): User question to retrieve context for.
        plugin_name (str | None): Optional plugin filter for search_plugin_docs.

    Returns:
        list[str]: Retrieved context as a single-item list, or an empty list
        when no context is returned.
    """
    try:
        chat_service = import_module("api.services.chat_service")
    except ImportError as exc:
        raise RuntimeError("Could not import chatbot retrieval modules") from exc

    execute_search_tools = getattr(chat_service, "_execute_search_tools")

    # Use the input question as both query and keywords so each retrieval tool
    # can run without LLM-generated tool parameters.
    tool_calls = [
        {
            "tool": "search_jenkins_docs",
            "params": {
                "query": question,
                "keywords": question,
            },
        },
        {
            "tool": "search_plugin_docs",
            "params": {
                "query": question,
                "keywords": question,
                "plugin_name": plugin_name,
            },
        },
        {
            "tool": "search_stackoverflow_threads",
            "params": {
                "query": question,
            },
        },
        {
            "tool": "search_community_threads",
            "params": {
                "query": question,
                "keywords": question,
            },
        },
    ]
    retrieved_context = execute_search_tools(tool_calls)
    return [retrieved_context] if retrieved_context.strip() else []


def has_document_content(retrieval_context: list[str]) -> bool:
    """
    Check whether retrieved context holds more than tool headers and fallback messages.

    Args:
        retrieval_context (list[str]): Context returned by the search tools.

    Returns:
        bool: True when at least one tool returned document text.
    """
    config = import_module("api.config.loader").CONFIG
    fallbacks = {config["retrieval"]["empty_context_message"], "Nothing relevant"}
    for context in retrieval_context:
        sections = re.split(r"\[Result of the search tool \w+\]:", context)
        if any(text.strip() and text.strip() not in fallbacks for text in sections):
            return True
    return False


def build_response_prompt(
    question: str,
    retrieval_context: list[str],
    prompt_profile: str = "production",
) -> str:
    """
    Build the response-generation prompt for the selected prompt profile.

    Args:
        question (str): Eval input question.
        retrieval_context (list[str]): Retrieved Jenkins context.
        prompt_profile (str): Prompt profile name. Use "concise" for short,
            strictly grounded CI outputs, otherwise use the production prompt.

    Returns:
        str: Prompt for the response-generation model.
    """
    if prompt_profile == "concise":
        context_text = "\n\n".join(retrieval_context).strip()
        prompt_parts = [
            "Role:",
            "You are a Jenkins documentation assistant that answers only from "
            "provided retrieval context.",
            "",
            "Task:",
            "Answer the user question using only facts explicitly present in "
            "the retrieval context.",
            "If the context only partially answers the question, state only the "
            "supported part.",
            "If the context does not mention the answer, say: "
            '"The provided context does not mention this."',
            "Do not infer causes, fixes, UI steps, versions, plugin behavior, "
            "or recommendations unless the context directly states them.",
            "Output 1 to 2 complete sentences, no more than 60 words, and "
            "return only the final answer.",
            "",
            "Context:",
            "The following Jenkins documentation, plugin documentation, and "
            "community snippets were retrieved for the user question.",
            context_text,
            "",
            "User Question:",
            question.strip(),
            "",
            "Final Answer:",
        ]
        return "\n".join(prompt_parts)

    try:
        prompts = import_module("api.prompts.prompts")
    except ImportError as exc:
        raise RuntimeError("Could not import chatbot response prompt") from exc
    system_instruction = getattr(prompts, "SYSTEM_INSTRUCTION")

    context_text = "\n\n".join(retrieval_context).strip()
    return f"""{system_instruction}
            Chat History:

            Context (Documentation & Knowledge Base):
            {context_text}
            User Question:
            {question.strip()}

            Answer:
            """


def generate_output_with_ollama(
    question: str,
    retrieval_context: list[str],
    generation_config: GenerationConfig,
) -> str:
    """
    Generate actual_output with an Ollama model.

    Args:
        question (str): Eval input question.
        retrieval_context (list[str]): Context used to ground the answer.
        generation_config (GenerationConfig): Ollama generation settings.

    Returns:
        str: Generated answer text.

    Raises:
        RuntimeError: If Ollama is unavailable or returns an invalid response.
    """
    payload = {
        "model": generation_config.response_model,
        "prompt": build_response_prompt(
            question, retrieval_context, generation_config.prompt_profile
        ),
        "stream": False,
        "keep_alive": generation_config.runtime.keep_alive,
        "options": {
            "num_predict": generation_config.max_tokens,
            "num_ctx": generation_config.num_ctx,
            "temperature": generation_config.temperature,
            "seed": 42,
        },
    }
    data = json.dumps(payload).encode("utf-8")
    endpoint = generation_config.runtime.ollama_url.rstrip("/") + "/api/generate"
    req = request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with request.urlopen(
            req, timeout=generation_config.request_timeout
        ) as response:  # nosec B310
            result = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(
            "Could not generate eval output with Ollama. "
            f"Ensure Ollama is running at "
            f"'{generation_config.runtime.ollama_url}' and "
            f"'{generation_config.response_model}' is pulled."
        ) from exc

    generated = result.get("response")
    if not isinstance(generated, str):
        raise RuntimeError("Ollama returned an invalid generation response.")
    log_ollama_timings(result)
    return generated.strip()


def log_ollama_timings(result: dict[str, Any]) -> None:
    """
    Log Ollama timing fields used to inspect prompt-cache behavior.

    Args:
        result (dict[str, Any]): JSON response returned by Ollama generate API.
    """
    timing_fields = {
        "load_duration_ms": result.get("load_duration"),
        "prompt_eval_count": result.get("prompt_eval_count"),
        "prompt_eval_duration_ms": result.get("prompt_eval_duration"),
        "eval_count": result.get("eval_count"),
        "eval_duration_ms": result.get("eval_duration"),
    }
    formatted: dict[str, int | float] = {}
    for key, value in timing_fields.items():
        if not isinstance(value, (int, float)):
            continue
        formatted[key] = value / 1_000_000 if key.endswith("_ms") else value
    if formatted:
        logger.info(
            "Ollama timings %s",
            " ".join(
                f"{key}={value:.3f}" if isinstance(value, float) else f"{key}={value}"
                for key, value in formatted.items()
            ),
        )


def warm_prompt_cache(generation_config: GenerationConfig) -> None:
    """
    Warm Ollama with the configured response prompt profile.

    Prompt-cache warmup is an optimization only. If Ollama rejects the warmup
    request, generation should continue with normal requests instead of failing
    the whole shard up front.

    Args:
        generation_config (GenerationConfig): Output-generation settings.
    """
    logger.info("Warming Ollama prompt cache for %s", generation_config.response_model)
    warm_config = GenerationConfig(
        response_model=generation_config.response_model,
        runtime=generation_config.runtime,
        max_tokens=1,
        num_ctx=generation_config.num_ctx,
        temperature=generation_config.temperature,
        request_timeout=generation_config.request_timeout,
        prompt_profile=generation_config.prompt_profile,
    )
    try:
        generate_output_with_ollama(
            question="Warm the response prompt cache.",
            retrieval_context=["Prompt cache warm-up context."],
            generation_config=warm_config,
        )
    except RuntimeError as exc:
        logger.warning("Skipping prompt-cache warmup after Ollama warmup failure: %s", exc)


def build_response_entry(
    seed: dict[str, str],
    allow_empty_retrieval: bool,
    generation_config: GenerationConfig | None,
) -> dict[str, Any]:
    """
    Build an eval response entry.

    Args:
        seed (dict[str, str]): Eval seed record with ID and input question.
        allow_empty_retrieval (bool): Whether to allow entries with empty
            retrieval context.
        generation_config (GenerationConfig | None): Output-generation settings,
            or None to leave actual_output empty.

    Returns:
        dict[str, Any]: Response entry with actual_output and retrieved context.

    Raises:
        RuntimeError: If no context is retrieved and empty retrieval is not
        allowed.
    """
    question = seed["input"]
    retrieval_context = retrieve_context_from_tools(question, plugin_name=seed.get("plugin_name"))
    if not retrieval_context and not allow_empty_retrieval:
        raise RuntimeError(
            f"No RAG context retrieved for {seed['id']}. "
            "Check retrieval indexes and runtime dependencies."
        )

    actual_output = ""
    if generation_config is not None:
        actual_output = generate_output_with_ollama(
            question=question,
            retrieval_context=retrieval_context,
            generation_config=generation_config,
        )

    return {
        "id": seed["id"],
        "input": question,
        "actual_output": actual_output,
        "retrieval_context": retrieval_context,
    }


def select_records(
    records: list[dict[str, Any]],
    offset: int,
    limit: int | None,
) -> list[dict[str, Any]]:
    """Select a contiguous range of records for one workflow shard."""
    if offset < 0 or offset >= len(records):
        raise ValueError(f"offset must be between 0 and {len(records) - 1}")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")

    selected = records[offset:] if limit is None else records[offset : offset + limit]
    if limit is not None and len(selected) != limit:
        raise ValueError(
            f"Requested {limit} records at offset {offset}, found {len(selected)}"
        )
    return selected


def generate_outputs_from_responses(
    source_responses: Path,
    generation_config: GenerationConfig,
    offset: int = 0,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Fill actual_output using retrieval context stored in a response artifact."""
    source_records = load_json_list(source_responses)
    selected_records = select_records(source_records, offset, limit)
    generated_records: list[dict[str, Any]] = []

    for index, source_record in enumerate(selected_records, start=1):
        question_id = source_record.get("id")
        question = source_record.get("input")
        retrieval_context = source_record.get("retrieval_context")
        if not isinstance(question_id, str) or not question_id:
            raise ValueError("Every response entry must contain a valid id")
        if not isinstance(question, str) or not question:
            raise ValueError(f"{question_id}: input is invalid")
        if not has_valid_retrieval_context(retrieval_context):
            raise ValueError(f"{question_id}: retrieval_context is empty or invalid")

        logger.info(
            "[%d/%d] Generating %s input_chars=%d context_chars=%d",
            index,
            len(selected_records),
            question_id,
            len(question),
            sum(len(value) for value in retrieval_context),
        )
        started = time.perf_counter()
        actual_output = generate_output_with_ollama(
            question=question,
            retrieval_context=retrieval_context,
            generation_config=generation_config,
        )
        logger.info(
            "%s completed in %.3f seconds output_chars=%d",
            question_id,
            time.perf_counter() - started,
            len(actual_output),
        )
        logger.info("%s actual_output:\n%s", question_id, actual_output)

        generated_records.append(
            {
                "id": question_id,
                "input": question,
                "actual_output": actual_output,
                "retrieval_context": retrieval_context,
            }
        )

    return generated_records


def generate_responses(
    golden_dataset: Path,
    allow_empty_retrieval: bool,
    generation_config: GenerationConfig | None,
    offset: int = 0,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """
    Generate eval responses from the golden dataset.

    Args:
        golden_dataset (Path): Path to the golden dataset JSON file.
        allow_empty_retrieval (bool): Whether to allow empty retrieval context.
        generation_config (GenerationConfig | None): Output-generation settings,
            or None for retrieval-only mode.
        offset (int): Zero-based dataset offset.
        limit (int | None): Optional number of records to process.

    Returns:
        list[dict[str, Any]]: Generated response entries.

    Raises:
        ValueError: If duplicate eval IDs are found.
    """
    seed_records = load_seed_records(golden_dataset)

    seen_ids: set[str] = set()
    responses: list[dict[str, Any]] = []

    selected_records = select_records(seed_records, offset, limit)

    for index, seed in enumerate(selected_records, start=1):
        question_id = seed["id"]

        if question_id in seen_ids:
            raise ValueError(f"Duplicate eval id found: {question_id}")

        seen_ids.add(question_id)

        logger.info(
            "[%d/%d] Building response entry %s",
            index,
            len(selected_records),
            question_id,
        )
        started = time.perf_counter()
        responses.append(
            build_response_entry(
                seed=seed,
                allow_empty_retrieval=allow_empty_retrieval,
                generation_config=generation_config,
            )
        )
        elapsed = time.perf_counter() - started
        logger.info("%s completed in %.3f seconds", question_id, elapsed)

    return responses


def parse_args() -> argparse.Namespace:
    """
    Parse command-line arguments for response generation.

    Returns:
        argparse.Namespace: Parsed command-line arguments.
    """
    config_parser = argparse.ArgumentParser(add_help=False)
    config_parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_EVAL_CONFIG,
    )
    config_args, remaining_args = config_parser.parse_known_args()
    defaults = build_default_settings(load_eval_config(config_args.config))

    parser = argparse.ArgumentParser(
        description="Generate retrieval_context and actual_output entries for responses.json."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_EVAL_CONFIG,
        help="Path to the eval configuration JSON file.",
    )
    parser.add_argument(
        "--golden-dataset",
        type=Path,
        default=DEFAULT_GOLDEN_DATASET,
        help="Path to the golden dataset JSON file.",
    )
    parser.add_argument(
        "--responses",
        type=Path,
        default=DEFAULT_RESPONSES,
        help="Path where generated responses JSON should be written.",
    )
    parser.add_argument(
        "--source-responses",
        type=Path,
        default=None,
        help="Retrieval-complete responses artifact used by --generation-only.",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Zero-based record offset used for sharded execution.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional number of records to process from the offset.",
    )
    parser.add_argument(
        "--allow-empty-retrieval",
        action="store_true",
        help="Allow response entries when no retrieval context is returned.",
    )
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="Only fill retrieval_context and leave actual_output empty.",
    )
    parser.add_argument(
        "--generation-only",
        action="store_true",
        help="Fill actual_output from an existing retrieval-complete artifact.",
    )
    parser.add_argument(
        "--response-model",
        default=os.getenv("EVAL_RESPONSE_MODEL", defaults["response_model"]),
        help="Ollama model used for output generation.",
    )
    parser.add_argument(
        "--ollama-url",
        default=os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL),
        help="Ollama base URL used for output generation.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=defaults["max_tokens"],
        help="Maximum generated tokens per response.",
    )
    parser.add_argument(
        "--num-ctx",
        type=int,
        default=defaults["num_ctx"],
        help="Ollama context window size.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=defaults["temperature"],
        help="Ollama sampling temperature.",
    )
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=defaults["request_timeout"],
        help="Ollama request timeout in seconds.",
    )
    parser.add_argument(
        "--prompt-profile",
        choices=("production", "concise"),
        default=defaults["prompt_profile"],
        help="Response prompt profile used for generated outputs.",
    )
    parser.add_argument(
        "--keep-alive",
        default=defaults["keep_alive"],
        help="Ollama keep_alive value for the response model.",
    )
    parser.add_argument(
        "--warm-prompt-cache",
        action="store_true",
        default=defaults["warm_prompt_cache"],
        help="Warm Ollama with the selected prompt profile before generation.",
    )
    return parser.parse_args(remaining_args, namespace=config_args)


def main() -> None:
    """Generate and write the responses dataset."""
    configure_logging()
    args = parse_args()
    if args.retrieval_only and args.generation_only:
        raise ValueError("--retrieval-only and --generation-only are mutually exclusive")
    if args.generation_only and args.source_responses is None:
        raise ValueError(
            "--generation-only requires --source-responses pointing to a "
            "retrieval-complete responses artifact."
        )
    if args.generation_only and not args.source_responses.exists():
        raise ValueError(
            f"--source-responses does not exist: {args.source_responses}"
        )

    generation_config = GenerationConfig(
        response_model=args.response_model,
        runtime=OllamaRuntimeConfig(
            ollama_url=args.ollama_url,
            keep_alive=args.keep_alive,
        ),
        max_tokens=args.max_tokens,
        num_ctx=args.num_ctx,
        temperature=args.temperature,
        request_timeout=args.request_timeout,
        prompt_profile=args.prompt_profile,
    )
    if args.generation_only:
        if args.warm_prompt_cache:
            warm_prompt_cache(generation_config)
        responses = generate_outputs_from_responses(
            source_responses=args.source_responses,
            generation_config=generation_config,
            offset=args.offset,
            limit=args.limit,
        )
    else:
        responses = generate_responses(
            golden_dataset=args.golden_dataset,
            allow_empty_retrieval=args.allow_empty_retrieval,
            generation_config=None if args.retrieval_only else generation_config,
            offset=args.offset,
            limit=args.limit,
        )

    write_json_list(args.responses, responses)

    if (
        args.retrieval_only
        and not args.allow_empty_retrieval
        and not any(has_document_content(entry["retrieval_context"]) for entry in responses)
    ):
        raise RuntimeError(
            "No question retrieved any document content, only fallback messages. "
            "Check that the retrieval indexes and metadata match this branch."
        )

    logger.info(
        "Created %s with %d response entries.",
        args.responses,
        len(responses),
    )


if __name__ == "__main__":
    main()
