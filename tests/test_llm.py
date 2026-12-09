import pytest
from pydantic import BaseModel

from rootsense.config import Settings
from rootsense.llm import LLMError, get_llm, model_name, structured_call


class Out(BaseModel):
    x: int


def test_openai_compat_provider_builds_without_network():
    s = Settings(
        _env_file=None, llm_provider="openai_compat", openai_api_key="test-key", openai_model="m", llm_max_retries=3
    )
    llm = get_llm(s)
    assert llm.model_name == "m" and llm.max_retries == 3
    assert str(llm.openai_api_base).startswith("https://openrouter.ai")
    llm.with_structured_output(Out, include_raw=True)  # function_calling default must not raise
    assert model_name(s) == "m"


def test_openai_compat_requires_key():
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        get_llm(Settings(llm_provider="openai_compat", openai_api_key=""))


class _FlakyToolLLM:
    """First call fails the way Groq does when the model names a tool that wasn't offered."""

    def __init__(self, error: str) -> None:
        self.error, self.calls = error, 0

    def with_structured_output(self, schema, include_raw=False):
        return self

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(self.error)
        return {"raw": None, "parsed": Out(x=1), "parsing_error": None}


def test_structured_call_retries_unknown_tool_reply():
    llm = _FlakyToolLLM("Error code: 400 - Tool call validation failed: tool call validation failed: ...")
    out, _ = structured_call(llm, Out, "sys", "user", node="n")
    assert out.x == 1 and llm.calls == 2


def test_structured_call_does_not_retry_other_errors():
    llm = _FlakyToolLLM("Error code: 401 - invalid api key")
    with pytest.raises(RuntimeError, match="401"):
        structured_call(llm, Out, "sys", "user", node="n")
    assert llm.calls == 1


def test_auto_method_uses_json_schema_only_for_strict_compatible_schemas():
    from typing import Any

    from rootsense.llm import _strict_schema_ok

    class FreeForm(BaseModel):
        params: dict[str, Any]

    assert _strict_schema_ok(Out) is True
    assert _strict_schema_ok(FreeForm) is False
    s = Settings(_env_file=None, llm_provider="openai_compat", openai_api_key="k", openai_structured_method="auto")
    llm = get_llm(s)
    llm.with_structured_output(Out, include_raw=True)  # json_schema path builds without network
    llm.with_structured_output(FreeForm, include_raw=True)  # function_calling path
