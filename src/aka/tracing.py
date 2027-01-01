"""Optional LangSmith tracing. Off unless LANGSMITH_TRACING=true and an API key are set.

When off, `traceable` returns functions unchanged and langsmith is never imported.
When on, prompts, evidence and answers are sent to LangSmith. Owner fields and email addresses
are masked first, because trace viewers are not subject to this app's role checks.
"""
import logging
import re
from typing import Any, Callable

from aka.config import settings

logger = logging.getLogger(__name__)

MASK = "[REDACTED]"
_MASKED_KEYS = {"owner_email", "owner_name"}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Evidence is embedded in prompts as JSON text, so owner fields must be masked there too.
_OWNER_IN_JSON = re.compile(r'(\\*"owner_(?:name|email)\\*"\s*:\s*\\*")[^"\\]*')


def redact(value: Any) -> Any:
    """Mask owner fields and email addresses at any depth."""
    if isinstance(value, dict):
        return {k: MASK if str(k).lower() in _MASKED_KEYS else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _EMAIL.sub(MASK, _OWNER_IN_JSON.sub(lambda m: m.group(1) + MASK, value))
    if hasattr(value, "model_dump"):
        return redact(value.model_dump())
    return value


def _create_client() -> Any:
    if not settings.langsmith_tracing:
        return None
    if not settings.langsmith_api_key:
        logger.warning("LANGSMITH_TRACING is on but LANGSMITH_API_KEY is empty; tracing disabled.")
        return None
    try:
        from langsmith import Client
    except ImportError:
        logger.warning("LANGSMITH_TRACING is on but langsmith is not installed; tracing disabled.")
        return None
    return Client(
        api_url=settings.langsmith_endpoint,
        api_key=settings.langsmith_api_key,
        hide_inputs=redact,
        hide_outputs=redact,
    )


_client = _create_client()


def traceable(name: str, run_type: str = "chain") -> Callable:
    """Decorator that records a function as a LangSmith run, or does nothing when tracing is off."""
    if _client is None:
        return lambda fn: fn
    from langsmith import traceable as ls_traceable

    return ls_traceable(
        name=name, run_type=run_type, client=_client,
        project_name=settings.langsmith_project, enabled=True,
    )


def wrap_llm_client(openai_client: Any) -> Any:
    """Record each LLM call (prompt, output, token counts) when tracing is on."""
    if _client is None:
        return openai_client
    from langsmith.wrappers import wrap_openai

    return wrap_openai(openai_client, tracing_extra={"client": _client})
