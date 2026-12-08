"""Action registry: the ONLY things the executor can do, each mapped to a demo-service admin endpoint.

Skills reference these names in their `actions` allowlist. Parameters are validated with Pydantic, so an LLM
cannot smuggle arbitrary values (e.g. a pool size of 10_000) into an admin call.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


class NoParams(BaseModel):
    pass


class ResizePoolParams(BaseModel):
    size: int = Field(ge=10, le=50)


class CircuitBreakerParams(BaseModel):
    dependency: Literal["payments-api"] = "payments-api"


@dataclass(frozen=True)
class ActionSpec:
    method: str
    path: str
    params: type[BaseModel]
    description: str


ACTIONS: dict[str, ActionSpec] = {
    "restart_service": ActionSpec("POST", "/admin/restart", NoParams, "Restart the orders worker process"),
    "resize_db_pool": ActionSpec("POST", "/admin/db/pool", ResizePoolParams, "Set DB pool size (10-50)"),
    "enable_circuit_breaker": ActionSpec(
        "POST", "/admin/circuit-breaker", CircuitBreakerParams, "Fail fast + fallback for a dependency"
    ),
    "rollback_deploy": ActionSpec("POST", "/admin/rollback", NoParams, "Roll back to the previous release"),
    "cleanup_disk": ActionSpec("POST", "/admin/disk/cleanup", NoParams, "Delete rotated logs and temp files"),
    "failover_cache": ActionSpec("POST", "/admin/cache/failover", NoParams, "Fail over to the cache replica"),
}


def validate_params(name: str, params: dict[str, Any]) -> dict[str, Any]:
    return ACTIONS[name].params.model_validate(params).model_dump()


class ActionRunner(Protocol):
    def run(self, name: str, params: dict[str, Any]) -> tuple[bool, str]: ...
    def healthy(self) -> bool: ...


class HttpActionRunner:
    """Calls the demo service admin API."""

    def __init__(self, base_url: str, timeout: float = 10.0, admin_token: str = "") -> None:
        headers = {"x-admin-token": admin_token} if admin_token else {}
        self.client = httpx.Client(base_url=base_url, timeout=timeout, headers=headers)

    def run(self, name: str, params: dict[str, Any]) -> tuple[bool, str]:
        spec = ACTIONS[name]
        try:
            resp = self.client.request(spec.method, spec.path, json=params or None)
            return resp.is_success, f"{resp.status_code} {resp.text[:200]}"
        except httpx.HTTPError as e:
            return False, f"request failed: {e}"

    def healthy(self) -> bool:
        try:
            return self.client.get("/health").json().get("status") == "ok"
        except (httpx.HTTPError, ValueError):
            return False
