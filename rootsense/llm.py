"""LLM provider switch and the single entry point for structured LLM calls."""

from __future__ import annotations

import logging
import time
from typing import Any, TypeVar

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from rootsense.config import Settings
from rootsense.state import LLMUsage

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_MALFORMED_TOOL_REPLY = ("tool call validation failed", "did not call a tool")


class LLMError(RuntimeError):
    pass


def get_llm(settings: Settings) -> BaseChatModel:
    """Return a chat model for the configured provider. Imports are lazy so unused providers need no deps."""
    if settings.llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=settings.llm_temperature,
            num_ctx=settings.ollama_num_ctx,  # Ollama's default window silently truncates long prompts
        )
    if settings.llm_provider == "bedrock":
        if not settings.bedrock_model_id:
            raise LLMError("Set BEDROCK_MODEL_ID to a model / inference-profile ID enabled in your Bedrock console")
        try:
            from langchain_aws import ChatBedrockConverse
        except ImportError as e:  # pragma: no cover - optional dependency
            raise LLMError("Install the bedrock extra: pip install -e '.[bedrock]'") from e
        return ChatBedrockConverse(
            model=settings.bedrock_model_id,
            region_name=settings.aws_region,
            temperature=settings.llm_temperature,
        )
    if settings.llm_provider == "openai_compat":
        if not settings.openai_api_key:
            raise LLMError("Set OPENAI_API_KEY (your Groq / OpenRouter key) in .env or the environment")
        return _compat_chat(settings)
    raise LLMError(f"Unknown LLM_PROVIDER {settings.llm_provider!r}")


def _compat_chat(settings: Settings) -> BaseChatModel:
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as e:  # existing venvs predate this dependency
        raise LLMError('langchain-openai is missing: re-run `pip install -e ".[dev]"` (or `make install`)') from e

    default_method = settings.openai_structured_method

    class CompatChatOpenAI(ChatOpenAI):
        # Many hosted open-weight models support tool calling but not OpenAI's json_schema response format,
        # so the method is configurable (OPENAI_STRUCTURED_METHOD) instead of langchain's json_schema default.
        def with_structured_output(self, schema: Any, *, method: str = default_method, **kwargs: Any) -> Any:
            if method == "auto":
                method = "json_schema" if _strict_schema_ok(schema) else "function_calling"
            return super().with_structured_output(schema, method=method, **kwargs)

    return CompatChatOpenAI(
        model=settings.openai_model,
        base_url=settings.openai_base_url,
        api_key=settings.openai_api_key,
        temperature=settings.llm_temperature,
        max_retries=settings.llm_max_retries,
    )


def _strict_schema_ok(schema: Any) -> bool:
    """True if every object in the schema has fixed properties, which strict json_schema mode requires.

    A free-form `dict[str, Any]` field (an object with no `properties`) can't be expressed in strict mode.
    """
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return False

    def ok(node: Any) -> bool:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" not in node:
                return False
            return all(ok(v) for v in node.values())
        if isinstance(node, list):
            return all(ok(v) for v in node)
        return True

    return ok(schema.model_json_schema())


def model_name(settings: Settings) -> str:
    return {"ollama": settings.ollama_model, "bedrock": settings.bedrock_model_id}.get(
        settings.llm_provider, settings.openai_model
    )


def get_embeddings(settings: Settings) -> Embeddings | None:
    """Embedding model for history retrieval, or None for BM25-only. Bedrock (Titan) arrives in Phase 4."""
    if settings.retrieval != "hybrid" or settings.llm_provider != "ollama":
        return None
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(model=settings.ollama_embed_model, base_url=settings.ollama_base_url)


def structured_call(
    llm: BaseChatModel, schema: type[T], system: str, user: str, node: str, retries: int = 1
) -> tuple[T, LLMUsage]:
    """Call the LLM with a Pydantic output schema; return the parsed object and token usage.

    `include_raw=True` keeps the raw AIMessage so we can read `usage_metadata` (needed for cost-per-incident
    in Phase 3) and see parsing errors instead of an opaque exception. One retry covers the occasional
    malformed JSON from small local models.
    """
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(user)]
    runnable = llm.with_structured_output(schema, include_raw=True)
    usage = LLMUsage(node=node)
    last_error: Any = None
    for attempt in range(retries + 1):
        start = time.perf_counter()
        try:
            out = runnable.invoke(messages)
        except Exception as e:
            # Groq returns 400 when the model's reply breaks the tool contract: a tool name that wasn't offered
            # (gpt-oss sometimes lower-cases it) or no tool call at all. That's a malformed answer: retry it.
            if not any(m in str(e) for m in _MALFORMED_TOOL_REPLY) or attempt == retries:
                raise
            log.warning("%s: malformed tool reply (attempt %d): %s", node, attempt + 1, e)
            last_error = e
            continue
        usage = _add_usage(usage, out.get("raw"), (time.perf_counter() - start) * 1000)
        parsed = out.get("parsed")
        if isinstance(parsed, schema):
            return parsed, usage
        if isinstance(parsed, dict):
            return schema.model_validate(parsed), usage
        last_error = out.get("parsing_error")
        log.warning("%s: structured output failed (attempt %d): %s", node, attempt + 1, last_error)
    raise LLMError(f"{node}: could not parse {schema.__name__}: {last_error}")


def _add_usage(usage: LLMUsage, raw: Any, latency_ms: float) -> LLMUsage:
    meta = getattr(raw, "usage_metadata", None) or {}
    return LLMUsage(
        node=usage.node,
        input_tokens=usage.input_tokens + int(meta.get("input_tokens", 0)),
        output_tokens=usage.output_tokens + int(meta.get("output_tokens", 0)),
        latency_ms=usage.latency_ms + latency_ms,
    )
