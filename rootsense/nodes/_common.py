from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from rootsense.state import IncidentState, TraceEvent


def trace(node: str, message: str, started: float) -> list[TraceEvent]:
    """A one-element list, ready to be returned under the `trace` key (append reducer)."""
    return [
        TraceEvent(
            ts=datetime.now(UTC),
            node=node,
            message=message,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
    ]


def windows(state: IncidentState) -> tuple[datetime, datetime, datetime]:
    """(baseline_start, window_start, window_end). Baseline is the equally long period before the window."""
    t = state["triage"]
    length: timedelta = t.window_end - t.window_start
    return t.window_start - length, t.window_start, t.window_end
