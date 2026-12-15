"""Thin OpenAI client wrapper for the local vLLM endpoint."""
import json
import logging
from typing import Any, Dict, List, Optional
from openai import OpenAI
from aka.config import settings

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.base_url = base_url or settings.vllm_base_url
        self.api_key = api_key or settings.vllm_api_key
        self.model = model or settings.llm_model
        self.client = OpenAI(base_url=self.base_url, api_key=self.api_key)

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

