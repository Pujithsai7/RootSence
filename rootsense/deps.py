"""Dependencies injected into graph nodes. Tests build a Deps with fakes; production uses from_settings()."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from rootsense.actions import ActionRunner, HttpActionRunner
from rootsense.config import Settings
from rootsense.llm import get_embeddings, get_llm
from rootsense.skills import Skill, load_skills
from rootsense.sources.base import HistorySource, LogSource, MetricSource
from rootsense.sources.history import LocalHistorySource
from rootsense.sources.local import LocalLogSource, LocalMetricSource


@dataclass
class Deps:
    settings: Settings
    llm: BaseChatModel
    logs: LogSource
    metrics: MetricSource
    history: HistorySource
    skills: dict[str, Skill]
    actions: ActionRunner

    @classmethod
    def from_settings(cls, settings: Settings) -> Deps:
        if settings.sources == "cloudwatch":
            from rootsense.sources.cloudwatch import CloudWatchLogSource, CloudWatchMetricSource

            logs: LogSource = CloudWatchLogSource(settings.cw_log_group, settings.aws_region)
            metrics: MetricSource = CloudWatchMetricSource(settings.cw_metric_namespace, settings.aws_region)
        else:
            logs, metrics = LocalLogSource(settings.log_dir), LocalMetricSource(settings.metrics_dir)
        return cls(
            settings=settings,
            llm=get_llm(settings),
            logs=logs,
            metrics=metrics,
            history=LocalHistorySource(settings.postmortems_dir, get_embeddings(settings)),
            skills=load_skills(settings.skills_dir),
            actions=HttpActionRunner(settings.service_base_url, admin_token=settings.admin_token),
        )
