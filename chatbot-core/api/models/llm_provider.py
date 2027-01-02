"""
LLM Provider Interface

Defines an abstract class for all callable LLMs.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator

# pylint: disable=too-few-public-methods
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
