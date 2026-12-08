"""Data-source interfaces. Agents depend on these, never on files or cloud SDKs directly.

Phase 1 ships local file implementations; Phase 4 adds CloudWatch / vector-store implementations behind the
same Protocols, so no node changes when we move to AWS.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

LogRecord = dict[str, Any]  # {"ts", "level", "logger", "message", "service", ...}
MetricPoint = dict[str, Any]  # {"ts", "service", <metric_name>: float, ...}


class LogSource(Protocol):
    def query(self, service: str, start: datetime, end: datetime) -> list[LogRecord]: ...


class MetricSource(Protocol):
    def query(self, service: str, start: datetime, end: datetime) -> list[MetricPoint]: ...


class HistorySource(Protocol):
    def search(self, query: str, k: int = 3) -> list[tuple[str, str, float, str]]:
        """Return (doc_id, title, score, snippet) tuples, best first."""
        ...
