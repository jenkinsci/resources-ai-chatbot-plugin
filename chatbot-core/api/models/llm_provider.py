"""
LLM Provider Interface

Defines an abstract class for all callable LLMs.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator


# pylint: disable=too-few-public-methods
class _IncompleteStreamSentinel(str):
    """A unique, empty ``str`` sentinel marking a cut-off reply.

    A provider yields this as the final item of
    :meth:`LLMProvider.generate_stream` when the model's reply was cut off -
    the stream ended without a finish reason, or with the finish reason
    ``"length"`` (the token limit). It is an empty string so it is harmless if
    ever shown, and it is identity-checked (``token is INCOMPLETE_STREAM``) so
    it never collides with real content. Signalling this way lets a provider
    report an incomplete reply without raising inside its async generator.
    """

    __slots__ = ()


INCOMPLETE_STREAM = _IncompleteStreamSentinel()


class LLMProvider(ABC):
    """
    Abstract class for LLM providers. 
    A local model or an external API extend/implement it.
    """

    @abstractmethod
    def generate(self, prompt: str, max_tokens: int) -> str:
        """
        Generate a response given a prompt.
        """

    @abstractmethod
    async def generate_stream(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[str, None]:
        """
        Generate a response incrementally given a prompt.

        A provider that can tell its reply was cut off should yield
        ``INCOMPLETE_STREAM`` as the final item, so the caller streams what
        arrived but does not persist a partial reply.
        """

    def generate_with_status(self, prompt: str, max_tokens: int) -> tuple[str, bool]:
        """
        Generate a response and return (text, succeeded).
        Providers that handle failures gracefully can override this to return
        (fallback_message, False) instead of raising.
        """
        return self.generate(prompt, max_tokens), True

    async def generate_stream_with_status(
        self, prompt: str, max_tokens: int
    ) -> AsyncGenerator[tuple[str, bool], None]:
        """
        Stream response chunks paired with a boolean success flag.
        Providers that handle failures gracefully can override this to yield
        (fallback_message, False) instead of raising.
        """
        async for token in self.generate_stream(prompt, max_tokens):
            yield token, True
