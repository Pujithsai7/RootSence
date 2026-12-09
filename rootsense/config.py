from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: Literal["ollama", "bedrock", "openai_compat"] = "ollama"
    ollama_model: str = "qwen2.5:7b"
    ollama_base_url: str = "http://localhost:11434"
    ollama_num_ctx: int = 8192
    bedrock_model_id: str = ""  # model or inference-profile ID enabled in your account/region
    aws_region: str = "us-east-1"
    # Any OpenAI-compatible endpoint (Groq, OpenRouter, Together, vLLM...). Key comes from env/.env only.
    openai_base_url: str = "https://openrouter.ai/api/v1"
    openai_api_key: str = ""
    openai_model: str = "google/gemma-4-26b-a4b-it:free"  # open weights, tool calling
    # function_calling suits most hosted open-weight models. "auto" uses strict json_schema where the schema
    # allows it and tool calling otherwise: on Groq this avoids the 400s its server-side tool-call checks raise.
    openai_structured_method: Literal["function_calling", "json_schema", "auto"] = "function_calling"
    llm_max_retries: int = 6  # SDK retries 429/5xx with exponential backoff (honours Retry-After)
    llm_temperature: float = 0.0
    retrieval: Literal["hybrid", "bm25"] = "hybrid"
    ollama_embed_model: str = "nomic-embed-text"

    confidence_threshold: float = 0.6
    max_rca_iterations: int = 2  # total root-cause passes (1 initial + 1 refinement)
    verify_attempts: int = 10  # health checks after executing actions
    verify_interval_s: float = 1.0

    service_base_url: str = "http://localhost:8080"
    log_dir: Path = ROOT / "var" / "logs"
    metrics_dir: Path = ROOT / "var" / "metrics"
    reports_dir: Path = ROOT / "reports"
    skills_dir: Path = ROOT / "skills"
    postmortems_dir: Path = ROOT / "data" / "postmortems"
    log_level: str = "INFO"

    # AWS. Defaults keep everything local; the CDK stack sets these on the copilot Lambda.
    sources: Literal["local", "cloudwatch"] = "local"
    cw_log_group: str = "/rootsense/orders"
    cw_metric_namespace: str = "RootSense"
    checkpointer: Literal["memory", "dynamodb"] = "memory"
    dynamodb_table: str = "rootsense-checkpoints"
    approval: Literal["cli", "sns"] = "cli"
    sns_topic_arn: str = ""
    admin_token: str = ""  # sent as x-admin-token to the demo service's /admin/* API when set
    reports_bucket: str = ""  # when set, reports also go to S3 and an incident record to DynamoDB
    incidents_table: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
