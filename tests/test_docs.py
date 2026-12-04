"""The documentation agrees with the code: generated tables are current, links resolve, every
command is documented, and everything the skill names exists."""

import re

import pytest

from conftest import TOOLKIT

DOCS = sorted(
    [TOOLKIT / name for name in ("README.md", "CONTRIBUTING.md", "CHANGELOG.md")]
    + list((TOOLKIT / "docs").glob("*.md"))
    + list((TOOLKIT / "skill").rglob("*.md"))
)
SKILL = sorted((TOOLKIT / "skill" / "country-grid-data").rglob("*.md"))
LINK = re.compile(r"\]\(([^)\s]+)\)")


def test_generated_blocks_are_current():
    from cgd import docgen

    assert docgen.stale() == [], "run `python -m cgd.docgen`"


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(TOOLKIT)))
def test_relative_links_resolve(doc):
    broken = []
    for target in LINK.findall(doc.read_text()):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        if not (doc.parent / target.split("#")[0]).exists():
            broken.append(target)
    assert broken == []


def test_every_command_is_documented():
    from cgd.cli import parser

    commands = parser()._subparsers._group_actions[0].choices
    text = (TOOLKIT / "docs" / "cli.md").read_text()
    stages = {"grid", "demand", "plants", "network", "renewables", "hydro", "assemble"}
    missing = [c for c in commands if c not in stages and f"cgd {c}" not in text]
    assert missing == []
    assert all(s in text for s in stages)


def skill_text():
    return "\n".join(p.read_text() for p in SKILL)


def test_skill_names_only_existing_checks_decisions_and_sources():
    from cgd import sources
    from cgd.checks import THRESHOLDS
    from cgd.decisions import catalogue

    text = skill_text()
    checks = set(re.findall(r"C-[A-Z]{2}-\d{2}", text))
    decisions = set(re.findall(r"D-[A-Z]{2}-\d{2}", text))
    fetched = set(re.findall(r"cgd sources fetch ([a-z_]+)", text))  # SOURCE placeholders are upper case
    assert checks - set(THRESHOLDS) == set()
    assert decisions - set(catalogue()) == set()
    assert fetched - set(sources.registry()) == set()


def test_skill_names_only_existing_profile_fields():
    from cgd.profile import FIELDS

    sections = {"weather", "grid", "demand", "plants", "renewables", "hydro", "dispatch"}
    named = {
        m.split(":")[0]
        for m in re.findall(r"`([a-z_]+(?:\.[a-z_]+)+)(?::[^`]*)?`", skill_text())
        if m.split(".")[0] in sections
    }
    unknown = {f for f in named if f not in FIELDS and not any(k.startswith(f + ".") for k in FIELDS)}
    assert unknown == set()


def test_skill_front_matter():
    text = (TOOLKIT / "skill" / "country-grid-data" / "SKILL.md").read_text()
    front = text.split("---")[1]
    assert re.search(r"^name: country-grid-data$", front, re.M)
    description = re.search(r"^description: (.+)$", front, re.M).group(1)
    assert 100 < len(description) <= 1024
    assert len(text.splitlines()) < 500
