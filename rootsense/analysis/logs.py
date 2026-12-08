"""Deterministic log analysis: normalise messages into signatures, count, and diff against a baseline."""

from __future__ import annotations

import re
from datetime import datetime

from rootsense.sources.base import LogRecord
from rootsense.state import LogSignature

# Order matters: specific patterns before the generic number pattern.
_NORMALISERS = [
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "<uuid>"),
    (re.compile(r"\bord_[A-Za-z0-9]+\b"), "<order_id>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<hex>"),
    # Keep errno-style codes ("Errno 28", "Error 111"): they identify the failure, unlike ids or durations.
    (re.compile(r"(?<!Errno )(?<!Error )(?<!\w)\d+(\.\d+)?"), "<n>"),
]
_EVENT_LOGGERS = {"deploy", "config"}
_RANKED_LEVELS = {"CRITICAL": 3, "ERROR": 2, "WARNING": 1}


def normalise(message: str) -> str:
    first_line = message.splitlines()[0] if message else ""
    for pattern, repl in _NORMALISERS:
        first_line = pattern.sub(repl, first_line)
    return first_line.strip()


def extract_signatures(records: list[LogRecord], baseline: list[LogRecord], top_n: int = 12) -> list[LogSignature]:
    """Group WARNING+ lines by signature. `is_new` = signature never seen in the baseline window."""
    baseline_sigs = {normalise(r["message"]) for r in baseline}
    groups: dict[tuple[str, str, str], list[LogRecord]] = {}
    for r in records:
        if r.get("level") not in _RANKED_LEVELS:
            continue
        key = (normalise(r["message"]), r["level"], r.get("logger", ""))
        groups.setdefault(key, []).append(r)

    sigs = [
        LogSignature(
            signature=sig,
            level=level,
            logger=logger,
            count=len(rs),
            first_seen=min(datetime.fromisoformat(r["ts"]) for r in rs),
            last_seen=max(datetime.fromisoformat(r["ts"]) for r in rs),
            is_new=sig not in baseline_sigs,
            example=rs[0]["message"][:300],
        )
        for (sig, level, logger), rs in groups.items()
    ]
    # New signatures first, then severity, then volume: what changed matters more than what is loud.
    sigs.sort(key=lambda s: (s.is_new, _RANKED_LEVELS[s.level], s.count), reverse=True)
    return sigs[:top_n]


def extract_events(records: list[LogRecord]) -> list[str]:
    """Change events (deploys, config reloads) in the window — classic suspects, often red herrings."""
    return [f"{r['ts']} {r['message']}" for r in records if r.get("logger") in _EVENT_LOGGERS]


def filter_by_terms(records: list[LogRecord], terms: str | None) -> list[LogRecord]:
    """Used on refinement passes to focus on lines matching the follow-up query."""
    words = [w for w in re.findall(r"[a-z0-9_]{3,}", (terms or "").lower())]
    if not words:
        return records
    return [r for r in records if any(w in r["message"].lower() for w in words)]
