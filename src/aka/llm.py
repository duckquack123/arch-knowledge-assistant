"""Thin OpenAI client wrapper for the local vLLM endpoint."""
import logging
import time
from typing import Any, Dict, List, Optional
from openai import OpenAI
from aka.config import settings
from aka.tracing import wrap_llm_client

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: Optional[int] = None,
    ):
        self.base_url = base_url or settings.vllm_base_url
        self.api_key = api_key or settings.vllm_api_key
        self.model = model or settings.llm_model
        # Callers (router, SQL tool) implement their own retry-with-feedback, so client-level
        # retries default low: otherwise an unreachable server stalls every call with backoff.
        retries = settings.llm_max_retries if max_retries is None else max_retries
        self.client = wrap_llm_client(
            OpenAI(base_url=self.base_url, api_key=self.api_key, max_retries=retries)
        )
        self._availability: Optional[bool] = None
        self._availability_checked_at = 0.0

    def is_available(self, timeout: float = 5.0, cache_seconds: float = 30.0) -> bool:
        """Return True if the endpoint is reachable AND serves the configured model.

        A server that answers but does not list the model (e.g. another service on the same
        port) counts as unavailable. The result is cached for `cache_seconds`.
        """
        now = time.monotonic()
        if self._availability is not None and now - self._availability_checked_at < cache_seconds:
            return self._availability
        try:
            models = self.client.with_options(timeout=timeout, max_retries=0).models.list()
            available = any(m.id == self.model for m in models.data)
            if not available:
                logger.warning(
                    f"LLM endpoint {self.base_url} is up but does not serve model '{self.model}'."
                )
        except Exception as e:
            logger.warning(f"LLM endpoint {self.base_url} unavailable: {e}")
            available = False
        self._availability = available
        self._availability_checked_at = now
        return available

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        response_format: Optional[Dict[str, Any]] = None,
        timeout: float = 60.0,
    ) -> str:
        """Call the local vLLM endpoint with OpenAI chat completion protocol."""
        try:
            kwargs: Dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
            if response_format:
                kwargs["response_format"] = response_format

            response = self.client.chat.completions.create(**kwargs)
            choice = response.choices[0]
            content = choice.message.content or ""
            return content.strip()
        except Exception as e:
            logger.error(f"Error calling LLM at {self.base_url}: {e}")
            raise


# Global singleton client
llm_client = LLMClient()
