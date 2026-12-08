"""SKILL.md loader. Progressive disclosure: the selector sees only name + description; the full body is
loaded for the single chosen skill. This keeps the selection prompt small (and cheap) as skills grow."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    applies_to: list[str]
    actions: list[str]
    path: Path

    def body(self) -> str:
        return _split(self.path.read_text(encoding="utf-8"))[1]


def _split(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise ValueError("SKILL.md must start with YAML frontmatter")
    _, front, body = text.split("---", 2)
    return yaml.safe_load(front), body.strip()


def load_skills(skills_dir: Path) -> dict[str, Skill]:
    skills = {}
    for path in sorted(Path(skills_dir).glob("*/SKILL.md")):
        meta, _ = _split(path.read_text(encoding="utf-8"))
        skill = Skill(
            name=meta["name"],
            description=meta["description"].strip(),
            applies_to=list(meta.get("applies_to", [])),
            actions=list(meta.get("actions", [])),
            path=path,
        )
        skills[skill.name] = skill
    return skills


def catalog(skills: dict[str, Skill]) -> str:
    return "\n".join(f"- {s.name}: {s.description}" for s in skills.values())
