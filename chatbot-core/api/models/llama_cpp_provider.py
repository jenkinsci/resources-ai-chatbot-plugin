"""
Llama.cpp Provider Implementation

Implements the LLMProvider interface using a local model.

This provider uses llama-cpp-python to run inference
on quantized models (GGUF format).
"""

# =========================
# Standard library imports
# =========================
import asyncio
import collections
import logging
import math
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from typing import AsyncGenerator, Callable, Optional

# =========================
# Third-party / local imports
# =========================
from api.config.loader import CONFIG
from api.models.llm_provider import LLMProvider
from utils import LoggerFactory
try:
    from llama_cpp import Llama
    LLAMA_CPP_AVAILABLE = True
except ImportError:
    LLAMA_CPP_AVAILABLE = False
    Llama = None
    logging.warning(
        "llama-cpp-python is not installed. "
        "LlamaCppProvider will be disabled."
    )

_STREAM_END = object()
_STARTED = object()
_BUSY = object()
_WORKER_DONE = object()
_BUSY_MESSAGE = (
    "The local model is busy: the request holding it looks stuck "
    "(see lock_timeout_seconds and first_token_timeout_seconds)."
)
_UNAVAILABLE_MESSAGE = (
    "LLM is not available. Please install llama-cpp-python and configure a model."
)
_WORKER_STOPPED_MESSAGE = "The LLM stream worker stopped before the stream ended."
_CLOSED_MESSAGE = "The LLM provider is closed."
_DEFAULT_LOCK_TIMEOUT_SECONDS = 300
_DEFAULT_FIRST_TOKEN_TIMEOUT_SECONDS = 900
_POLL_SECONDS = 1.0



class _FairLock:
    """
    Lock handed to waiters in arrival order, so generate() calls and streams
    take turns. A waiter can give up once the holder looks stuck: no first
    token within first_token_after seconds (prompt evaluation reports no
    progress), or no further token (see touch) within stuck_after seconds.
    Waiting behind holders that keep making progress never fails.
    """

    def __init__(self):
        self._mutex = threading.Lock()
        self._held = False
        self._progress_at = 0.0
        self._touched = False
        self._waiters: collections.deque = collections.deque()

    def acquire(
        self,
        stuck_after: Optional[float] = None,
        first_token_after: Optional[float] = None,
    ) -> bool:
        """
        Wait for the lock. With stuck_after, return False once the current
        holder looks stuck (see is_stuck).
        """
        with self._mutex:
            if not self._held:
                self._take()
                return True
            turn = threading.Event()
            self._waiters.append(turn)

        poll = None if stuck_after is None else min(_POLL_SECONDS, stuck_after)
        while not turn.wait(poll):
            with self._mutex:
                if turn.is_set():
                    break
                if self._stuck(stuck_after, first_token_after):
                    self._waiters.remove(turn)
                    return False
        return True

    def _take(self) -> None:
        self._held = True
        self._progress_at = time.monotonic()
        self._touched = False

    def _stuck(self, stuck_after: float, first_token_after: Optional[float]) -> bool:
        if not self._held:
            return False
        limit = stuck_after
        if not self._touched and first_token_after is not None:
            limit = first_token_after
        return time.monotonic() - self._progress_at > limit

    def release(self) -> None:
        """Hand the lock to the longest waiter, or free it."""
        with self._mutex:
            if not self._held:
                raise RuntimeError("release unlocked lock")
            if self._waiters:
                self._take()
                self._waiters.popleft().set()
            else:
                self._held = False

    def locked(self) -> bool:
        """Whether the lock is held."""
        with self._mutex:
            return self._held

    def touch(self) -> None:
        """Record that the holder produced a token."""
        with self._mutex:
            self._progress_at = time.monotonic()
            self._touched = True

    def is_stuck(
        self, stuck_after: float, first_token_after: Optional[float] = None
    ) -> bool:
        """
        Whether the holder has gone longer than first_token_after without a
        first token, or longer than stuck_after since its last one.
        """
        with self._mutex:
            return self._stuck(stuck_after, first_token_after)


@dataclass
class _StreamJob:
    """One stream request, shared between the loop and the stream worker."""

    prompt: str
    max_tokens: int
    send: Callable[[object], None]
    stop: threading.Event = field(default_factory=threading.Event)


llm_config = CONFIG["llm"]
logger = LoggerFactory.instance().get_logger("llm")


def _timeout_setting(name: str, default: float) -> float:
    """
    Read a timeout from the llm config. Anything that is not a positive,
    finite number falls back to the default, since zero or negative would
    fail every waiting request at once and a string would break the polling.
    """
    value = llm_config.get(name, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        logger.warning(
            "Invalid llm.%s %r, using the default of %s seconds.",
            name, value, default,
        )
        return default
    return value


class LlamaCppProvider(LLMProvider):
    """
    LLMProvider implementation for local llama.cpp models,
    or a safe fallback if llama-cpp is unavailable.
    """

    def __init__(self, *_args, **_kwargs):
        if not LLAMA_CPP_AVAILABLE:
            logger.warning(
                "llama-cpp-python is not installed. "
                "LlamaCppProvider is disabled."
            )
            self.llm = None
            self.lock = None
            self._stream_executor = None
            return

        self.llm = Llama(
            model_path=llm_config["model_path"],
            n_ctx=llm_config["context_length"],
            n_threads=llm_config["threads"],
            n_gpu_layers=llm_config["gpu_layers"],
            verbose=llm_config["verbose"],
        )
        self.lock = _FairLock()
        self.lock_timeout = _timeout_setting(
            "lock_timeout_seconds", _DEFAULT_LOCK_TIMEOUT_SECONDS
        )
        self.first_token_timeout = _timeout_setting(
            "first_token_timeout_seconds", _DEFAULT_FIRST_TOKEN_TIMEOUT_SECONDS
        )
        # Streams run one at a time on a worker of their own, so waiting
        # streams queue without holding a thread.
        self._stream_executor = _new_stream_executor()
        self._closed = False

    def open(self) -> None:
        """Accept streams again after close(). Does nothing if not closed."""
        if self._stream_executor is None or not self._closed:
            return
        self._stream_executor = _new_stream_executor()
        self._closed = False

    def close(self) -> None:
        """
        Shut down the stream worker. Queued streams never start, and the
        worker exits once the running one ends. Safe to call twice.
        """
        if self._stream_executor is None:
            return
        self._closed = True
        self._stream_executor.shutdown(wait=False, cancel_futures=True)

    def _collect_tokens(self, prompt: str, max_tokens: int) -> str:
        # Streamed so every token counts as progress for the lock, and a
        # long but healthy call is never mistaken for a stuck one.
        parts = []
        for chunk in self.llm(
            prompt=prompt,
            max_tokens=max_tokens,
            echo=False,
            stream=True,
        ):
            self.lock.touch()
            parts.append(_chunk_text(chunk) or "")
        return "".join(parts).strip()

    def generate(self, prompt: str, max_tokens: int) -> str:
        if not LLAMA_CPP_AVAILABLE:
            raise ImportError(
                "llama-cpp-python is not installed. "
                "LlamaCppProvider is unavailable."
            )

        if not self._acquire_model():
            logger.error(_BUSY_MESSAGE)
            raise RuntimeError(_BUSY_MESSAGE)
        try:
            return self._collect_tokens(prompt, max_tokens)

        except ValueError as exc:
            logger.error("Invalid model configuration: %s", exc)
            raise RuntimeError(
                "LLM model could not be initialized. "
                "Check the model path."
            ) from exc

        except (RuntimeError, OSError) as exc:
            logger.error(
                "Unexpected error during LLM generation: %s",
                exc,
            )
            return "Sorry, something went wrong during generation."

        finally:
            self.lock.release()

    def generate_with_status(self, prompt: str, max_tokens: int) -> tuple[str, bool]:
        """Generate a response and report success without raising on expected failures."""
        if not LLAMA_CPP_AVAILABLE:
            logger.warning("llama-cpp-python is not installed. LlamaCppProvider is unavailable.")
            return _UNAVAILABLE_MESSAGE, False

        if not self._acquire_model():
            logger.error(_BUSY_MESSAGE)
            return "Sorry, I'm having trouble generating a response right now.", False
        try:
            return self._collect_tokens(prompt, max_tokens), True

        except ValueError as exc:
            logger.error("Invalid model configuration: %s", exc)
            return "LLM model could not be initialized. Check the model path.", False

        except (RuntimeError, OSError) as exc:
            logger.error("Unexpected error during LLM generation: %s", exc)
            return "Sorry, something went wrong during generation.", False

        finally:
            self.lock.release()

    async def generate_stream(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[str, None]:
        """
        Generate a streaming response from llama.cpp.

        Retained for backward-compatible ``AsyncGenerator[str, None]`` callers:
        yields fallback text on operational errors and raises ``RuntimeError`` if
        the lock stays busy. Callers that need to distinguish failures from normal
        tokens should use ``generate_stream_with_status()``.

        Args:
            prompt: Input prompt for the model
            max_tokens: Maximum tokens to generate
        """
        async for token, _ok in self._stream_with_status(
            prompt, max_tokens, raise_on_busy=True
        ):
            yield token

    async def generate_stream_with_status(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[tuple[str, bool], None]:
        """Stream tokens paired with success status without raising on expected failures."""
        async for token, ok in self._stream_with_status(
            prompt, max_tokens, raise_on_busy=False
        ):
            yield token, ok

    def _stream_error_message(self, item: object, prompt: str) -> Optional[str]:
        """Map an expected stream error sentinel/exception to a fallback string."""
        if item is _WORKER_DONE:
            logger.error(_WORKER_STOPPED_MESSAGE)
            return "Sorry, an unexpected error occurred."
        if isinstance(item, ValueError):
            logger.error("Invalid model configuration: %s", item)
            return "LLM model could not be initialized. Check the model path."
        if isinstance(item, (RuntimeError, OSError)):
            logger.error(
                "Unexpected error during LLM streaming. Prompt preview: %s...",
                prompt[:100],
                exc_info=item,
            )
            return "Sorry, an unexpected error occurred."
        if isinstance(item, Exception):
            logger.error(
                "Unexpected error during LLM streaming. Prompt preview: %s...",
                prompt[:100],
                exc_info=item,
            )
            return "Sorry, an unexpected error occurred."
        return None

    async def _stream_with_status(
        self, prompt: str, max_tokens: int, *, raise_on_busy: bool
    ) -> AsyncGenerator[tuple[str, bool], None]:
        if not LLAMA_CPP_AVAILABLE:
            logger.warning("llama-cpp-python is not installed. LlamaCppProvider is unavailable.")
            yield (
                _UNAVAILABLE_MESSAGE
                if not raise_on_busy
                else "[llama-cpp-python is not installed. No LLM streaming available.]"
            ), False
            return

        loop = asyncio.get_running_loop()
        chunks: asyncio.Queue = asyncio.Queue()

        def send(item) -> None:
            try:
                loop.call_soon_threadsafe(chunks.put_nowait, item)
            except RuntimeError:
                # The loop is closed, so nobody is reading any more.
                job.stop.set()

        # The model runs in a worker that holds the lock only while it
        # generates and hands each chunk to the loop. The lock never waits
        # on the client reading the stream.
        job = _StreamJob(prompt, max_tokens, send)
        producing = None
        busy = False
        try:
            producing = self._submit(partial(self._produce, job))
            # Queued after anything the worker sent, so the stream always
            # ends, even if the job dies or is cancelled without a last word.
            asyncio.wrap_future(producing).add_done_callback(
                partial(_after_worker, chunks)
            )
            busy = not await self._wait_until_started(chunks)
            while not busy:
                item = await chunks.get()
                if item is _STREAM_END:
                    break
                if (error_msg := self._stream_error_message(item, prompt)) is not None:
                    yield error_msg, False
                    return

                text = _chunk_text(item)
                if text is not None:
                    yield text, True

        except ValueError as exc:
            logger.error("Invalid model configuration: %s", exc)
            yield "LLM model could not be initialized. Check the model path.", False

        except (RuntimeError, OSError) as exc:
            logger.error(
                "Unexpected error during LLM streaming. Prompt preview: %s...",
                prompt[:100],
                exc_info=exc,
            )
            yield "Sorry, an unexpected error occurred.", False

        finally:
            # The worker stops after the chunk it is on, then closes the
            # stream and releases the lock. A job still queued never starts.
            job.stop.set()
            if producing is not None:
                producing.cancel()

        if busy:
            logger.error(_BUSY_MESSAGE)
            if raise_on_busy:
                raise RuntimeError(_BUSY_MESSAGE)
            yield "Sorry, I'm having trouble generating a response right now.", False

    async def _wait_until_started(self, chunks: asyncio.Queue) -> bool:
        # The job may sit behind an earlier stream on the worker. Give up only
        # if whoever holds the model looks stuck.
        poll = min(_POLL_SECONDS, self.lock_timeout)
        while True:
            try:
                item = await asyncio.wait_for(chunks.get(), poll)
            except TimeoutError:
                if self.lock.is_stuck(self.lock_timeout, self.first_token_timeout):
                    return False
                continue
            if item is _WORKER_DONE:
                raise RuntimeError(_WORKER_STOPPED_MESSAGE)
            return item is _STARTED

    def _produce(self, job: _StreamJob) -> None:
        if job.stop.is_set():
            return
        if not self._acquire_model():
            job.send(_BUSY)
            return

        stream = None
        outcome = _STREAM_END
        try:
            if job.stop.is_set():
                return
            job.send(_STARTED)
            stream = self.llm(
                prompt=job.prompt,
                max_tokens=job.max_tokens,
                echo=False,
                stream=True,
            )
            if job.stop.is_set():
                return
            for chunk in stream:
                self.lock.touch()
                if job.stop.is_set():
                    return
                job.send(chunk)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            outcome = exc
        finally:
            try:
                if stream is not None:
                    stream.close()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.warning("Closing the LLM stream failed.", exc_info=True)
            finally:
                self.lock.release()
        # Sent once the model is free, so the stream ends after the lock does.
        job.send(outcome)

    def _acquire_model(self) -> bool:
        return self.lock.acquire(
            stuck_after=self.lock_timeout,
            first_token_after=self.first_token_timeout,
        )

    def _submit(self, job: Callable[[], None]) -> Future:
        if self._closed:
            # Without this, the failed submit below would build a new worker.
            raise RuntimeError(_CLOSED_MESSAGE)
        try:
            return self._stream_executor.submit(job)
        except Exception:
            # The job can be queued even when no worker could start, so
            # drop the executor rather than let a later worker run it.
            self._stream_executor.shutdown(wait=False, cancel_futures=True)
            self._stream_executor = _new_stream_executor()
            raise


def _new_stream_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="llama-stream")


def _after_worker(chunks: asyncio.Queue, finished: asyncio.Future) -> None:
    if not finished.cancelled():
        finished.exception()
    chunks.put_nowait(_WORKER_DONE)


def _chunk_text(chunk: dict) -> Optional[str]:
    choices = chunk.get("choices", [])
    if not choices:
        return None

    choice = choices[0]
    delta = choice.get("delta", {})
    if "content" in delta:
        return delta["content"]
    return choice.get("text")


llm_provider = None if CONFIG["is_test_mode"] else LlamaCppProvider()
