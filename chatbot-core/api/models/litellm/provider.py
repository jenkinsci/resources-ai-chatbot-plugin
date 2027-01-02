"""LiteLLM provider implementation for hosted and OpenAI-compatible models."""

from collections.abc import AsyncGenerator
from typing import Any

from litellm import acompletion, completion

from api.models.llm_provider import LLMProvider, INCOMPLETE_STREAM
from utils import LoggerFactory

logger = LoggerFactory.instance().get_logger("api")

# Shown to the user when a reply was cut off. The turn is reported as unsuccessful
# so the partial reply is streamed but never saved to memory.
INCOMPLETE_REPLY_FALLBACK = "Sorry, I'm having trouble generating a response right now."


class LiteLLMProvider(LLMProvider):
    """Generate responses through LiteLLM's unified completion interface."""

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        api_base: str | None = None,
        timeout: int = 60,
    ) -> None:
        if not model:
            raise ValueError("A LiteLLM model is required.")
        if timeout <= 0:
            raise ValueError("LiteLLM timeout must be greater than zero.")

        self.model = model
        self.api_key = api_key
        self.api_base = api_base
        self.timeout = timeout

    def _request_kwargs(self, prompt: str, max_tokens: int) -> dict[str, Any]:
        """Build request arguments shared by synchronous and streaming calls."""
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "timeout": self.timeout,
        }
        if self.api_key is not None:
            request_kwargs["api_key"] = self.api_key
        if self.api_base is not None:
            request_kwargs["api_base"] = self.api_base
        return request_kwargs

    def generate(self, prompt: str, max_tokens: int) -> str:
        """Generate a complete response through LiteLLM."""
        response = completion(**self._request_kwargs(prompt, max_tokens))
        choices = getattr(response, "choices", None) or []
        if not choices:
            return ""

        message = getattr(choices[0], "message", None)
        return getattr(message, "content", None) or ""

    async def generate_stream(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[str, None]:
        """Generate a response token-by-token through LiteLLM.

        If the stream ends without a finish_reason (cut before the model
        completed its reply) or with the finish_reason "length" (cut off by the
        token limit), the reply is incomplete: the tokens that arrived are
        yielded and then ``INCOMPLETE_STREAM`` is yielded as the final item, so
        the caller can avoid saving a partial reply. This is a normal outcome,
        not an error, so nothing is raised.
        """
        response = await acompletion(
            **self._request_kwargs(prompt, max_tokens),
            stream=True,
        )

        finish_reason = None
        async for chunk in response:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue

            # The terminal chunk carries the finish_reason (with an empty
            # delta); keep the latest so it survives into the check below.
            finish_reason = getattr(choices[0], "finish_reason", None)

            delta = getattr(choices[0], "delta", None)
            content = getattr(delta, "content", None)
            if content:
                yield content

        if finish_reason is None or finish_reason == "length":
            reason = (
                "without a finish_reason"
                if finish_reason is None
                else f"with finish_reason {finish_reason!r}"
            )
            # The reply was cut off. Don't raise inside the generator; signal it
            # gracefully with the sentinel so the caller streams what arrived
            # but skips persisting the partial reply.
            logger.warning("Model stream ended %s, reply is incomplete", reason)
            yield INCOMPLETE_STREAM

    async def generate_stream_with_status(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[tuple[str, bool], None]:
        """Stream tokens paired with a success flag.

        Reuses ``generate_stream`` and turns its ``INCOMPLETE_STREAM`` sentinel into a
        ``(fallback, False)`` result: a cut-off reply still streams the tokens that
        arrived, but the turn is reported as unsuccessful so the partial reply is not
        saved to memory.
        """
        async for token in self.generate_stream(prompt, max_tokens):
            if token is INCOMPLETE_STREAM:
                yield INCOMPLETE_REPLY_FALLBACK, False
                return
            yield token, True
