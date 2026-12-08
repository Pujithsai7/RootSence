import typing

from rootsense.actions import ACTIONS
from rootsense.config import ROOT
from rootsense.skills import catalog, load_skills
from rootsense.sources.history import LocalHistorySource
from rootsense.state import Category

SKILLS = load_skills(ROOT / "skills")


def test_six_skills_with_required_frontmatter():
    assert len(SKILLS) == 6
    for s in SKILLS.values():
        assert s.description and s.applies_to and s.actions
        for section in ("## Diagnosis checks", "## Remediation steps", "## Rollback", "## Risk"):
            assert section in s.body(), f"{s.name} missing {section}"


def test_every_skill_action_exists_in_registry():
    for s in SKILLS.values():
        assert set(s.actions) <= set(ACTIONS), s.name


def test_every_category_has_a_skill():
    categories = set(typing.get_args(Category)) - {"unknown"}
    assert categories == {c for s in SKILLS.values() for c in s.applies_to}


def test_catalog_is_progressive_disclosure():
    text = catalog(SKILLS)
    assert "db-pool-exhaustion" in text and "## Remediation steps" not in text


def test_history_retrieves_matching_postmortem():
    hits = LocalHistorySource(ROOT / "data" / "postmortems").search("OSError Errno 28 No space left on device")
    assert hits[0][0] == "2026-01-17-receipts-volume-full"
