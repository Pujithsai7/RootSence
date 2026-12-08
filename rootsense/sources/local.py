"""Local file sources: the demo service writes JSON lines to var/logs and var/metrics."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from rootsense.sources.base import LogRecord, MetricPoint

log = logging.getLogger(__name__)


def _read_window(path: Path, service: str, start: datetime, end: datetime) -> list[dict]:
    if not path.exists():
        log.warning("source file %s does not exist", path)
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # a partially written last line while the service is running
            if rec.get("service") != service:
                continue
            ts = datetime.fromisoformat(rec["ts"])
            if start <= ts <= end:
                out.append(rec)
    return out


class LocalLogSource:
    def __init__(self, log_dir: Path) -> None:
        self.log_dir = Path(log_dir)

    def query(self, service: str, start: datetime, end: datetime) -> list[LogRecord]:
        # shortcut: full file scan per query, fine for demo-sized files; CloudWatch Insights replaces it in Phase 4
        return _read_window(self.log_dir / f"{service}.jsonl", service, start, end)


class LocalMetricSource:
    def __init__(self, metrics_dir: Path) -> None:
        self.metrics_dir = Path(metrics_dir)

    def query(self, service: str, start: datetime, end: datetime) -> list[MetricPoint]:
        return _read_window(self.metrics_dir / f"{service}.jsonl", service, start, end)
