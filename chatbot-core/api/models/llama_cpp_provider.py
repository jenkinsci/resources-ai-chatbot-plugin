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
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Lock
from typing import AsyncGenerator, Optional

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

llm_config = CONFIG["llm"]
logger = LoggerFactory.instance().get_logger("llm")


class LlamaCppProvider(LLMProvider if LLAMA_CPP_AVAILABLE else object):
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
            return

        self.llm = Llama(
            model_path=llm_config["model_path"],
            n_ctx=llm_config["context_length"],
            n_threads=llm_config["threads"],
            n_gpu_layers=llm_config["gpu_layers"],
            verbose=llm_config["verbose"],
        )
        self.lock = Lock()
        # Streams queue on the gate without holding a thread, and their model
        # steps run on a worker of their own, so waiting requests can never
        # use up the threads the stream holding the lock needs.
        self._stream_gate = asyncio.Lock()
        self._stream_executor = _new_stream_executor()

    def generate(self, prompt: str, max_tokens: int) -> str:
        if not LLAMA_CPP_AVAILABLE:
            raise ImportError(
                "llama-cpp-python is not installed. "
                "LlamaCppProvider is unavailable."
            )

        try:
            with self.lock:
                output = self.llm(
                    prompt=prompt,
                    max_tokens=max_tokens,
                    echo=False,
                )
            return output["choices"][0]["text"].strip()

        except ValueError as exc:
            logger.error("Invalid model configuration: %s", exc)
            raise RuntimeError(
                "LLM model could not be initialized. "
                "Check the model path."
            ) from exc

        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.error(
                "Unexpected error during LLM generation: %s",
                exc,
            )
            return "Sorry, something went wrong during generation."

    async def generate_stream(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[str, None]:
        """
        Generate a streaming response from llama.cpp.

        Args:
            prompt: Input prompt for the model
            max_tokens: Maximum tokens to generate
        """
        if not LLAMA_CPP_AVAILABLE:
            yield (
                "[llama-cpp-python is not installed. "
                "No LLM streaming available.]"
            )
            return

        loop = asyncio.get_running_loop()
        stream = None
        step = None
        gated = False
        holding = False
        try:
            await self._stream_gate.acquire()
            gated = True
            # The lock is shared with generate(), so this can wait on a
            # blocking call that runs in another thread.
            acquiring = self._submit(loop, self.lock.acquire)
            try:
                await asyncio.wait((acquiring,))
            except asyncio.CancelledError:
                # The pending acquire now owns the gate and releases both.
                gated = False
                _after_done(acquiring, self._release_after_acquire)
                raise
            acquiring.result()
            holding = True

            # Creating the stream and every step after it run in the executor,
            # so nothing depends on llama.cpp keeping stream=True lazy, and
            # the lock stays held until the stream is closed.
            step = self._submit(
                loop,
                partial(
                    self.llm,
                    prompt=prompt,
                    max_tokens=max_tokens,
                    echo=False,
                    stream=True,
                ),
            )
            await asyncio.wait((step,))
            creating, step = step, None
            stream = creating.result()

            while True:
                step = self._submit(loop, next, stream, _STREAM_END)
                await asyncio.wait((step,))
                done_step, step = step, None
                chunk = done_step.result()
                if chunk is _STREAM_END:
                    break

                text = _chunk_text(chunk)
                if text is not None:
                    yield text

        except ValueError as exc:
            logger.error("Invalid model configuration: %s", exc)
            yield "Sorry, model configuration error."

        except Exception :  # pylint: disable=broad-exception-caught
            logger.error(
                "Unexpected error during LLM streaming. "
                "Prompt preview: %s...",
                prompt[:100],
                exc_info=True,
            )
            yield "Sorry, an unexpected error occurred."

        finally:
            if step is not None and stream is None:
                # Cancelled while the stream was being created: close it,
                # if it got created, once the call returns.
                _after_done(step, self._end_stream_after_create)
            elif step is not None:
                # Cancelled during a step: the thread may still be using the
                # model, so the stream is closed once it returns.
                _after_done(step, partial(self._end_stream_after_step, stream))
            elif holding:
                self._end_stream(stream)
            elif gated:
                self._stream_gate.release()

    def _submit(self, loop, func, *args) -> asyncio.Future:
        try:
            return loop.run_in_executor(self._stream_executor, func, *args)
        except Exception:
            # The task can be queued even when no worker could start, so
            # drop the executor rather than let a later worker run it.
            self._stream_executor.shutdown(wait=False, cancel_futures=True)
            self._stream_executor = _new_stream_executor()
            raise

    def _end_stream(self, stream) -> None:
        try:
            if stream is not None:
                stream.close()
        finally:
            self.lock.release()
            self._stream_gate.release()

    def _end_stream_after_step(self, stream, step: asyncio.Future) -> None:
        try:
            if not step.cancelled() and step.exception() is not None:
                logger.warning(
                    "LLM streaming step failed after the request was cancelled: %s",
                    step.exception(),
                )
        finally:
            self._end_stream(stream)

    def _end_stream_after_create(self, creating: asyncio.Future) -> None:
        stream = None
        if not creating.cancelled() and creating.exception() is None:
            stream = creating.result()
        self._end_stream_after_step(stream, creating)

    def _release_after_acquire(self, acquiring: asyncio.Future) -> None:
        try:
            if not acquiring.cancelled() and acquiring.exception() is None:
                self.lock.release()
        finally:
            self._stream_gate.release()


def _new_stream_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="llama-stream")


def _after_done(future: asyncio.Future, callback) -> None:
    if future.done():
        callback(future)
    else:
        future.add_done_callback(callback)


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
