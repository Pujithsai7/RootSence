import pytest
from pydantic import BaseModel

from rootsense.config import Settings
from rootsense.llm import LLMError, get_llm, model_name


class Out(BaseModel):
    x: int


def test_openai_compat_provider_builds_without_network():
    s = Settings(llm_provider="openai_compat", openai_api_key="test-key", openai_model="m", llm_max_retries=3)
    llm = get_llm(s)
    assert llm.model_name == "m" and llm.max_retries == 3
    assert str(llm.openai_api_base).startswith("https://openrouter.ai")
    llm.with_structured_output(Out, include_raw=True)  # function_calling default must not raise
    assert model_name(s) == "m"


def test_openai_compat_requires_key():
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        get_llm(Settings(llm_provider="openai_compat", openai_api_key=""))
