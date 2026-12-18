"""What this platform relies on from `pydantic-ai-skills` and the Harness beneath it.

Stored skills reach a run in memory, never as a skill library on disk, so the
Harness's directory discovery - and what it does with a library path that is
missing or unreadable - is never built for a run here. The materialised
`/workspace/skills/` tree is written for the sandbox's shell and read back only
for proposals; no loader indexes it. A release that starts reading a library
for programmatic skills fails here before it reaches a run.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic_ai_skills import Skill as ToolkitSkill
from pydantic_ai_skills import SkillWrapper

from app.agents.capabilities.skills import Skills, to_toolkit_skill
from app.db.models.skill import Skill, SkillResource


def _stored(name: str = "refunds") -> Skill:
    skill = MagicMock(spec=Skill)
    skill.id = uuid4()
    skill.name = name
    skill.description = "How refunds work."
    skill.content = "Ask for the order id."
    resource = MagicMock(spec=SkillResource)
    resource.name = "reference.md"
    resource.description = "Long reference"
    resource.content = "x" * 9000
    resource.encoding = "utf8"
    skill.resources = [resource]
    return skill


def test_a_stored_skill_is_a_plain_skill_not_a_decorated_function():
    """`doc_descriptions` only describes an `@skill` function with no description
    of its own; a stored skill always has one, so that path is never taken."""
    converted = to_toolkit_skill(_stored())

    assert type(converted) is ToolkitSkill
    assert not isinstance(converted, SkillWrapper)
    assert converted.description == "How refunds work."


def test_stored_skills_build_no_library_discovery():
    capability = Skills(skills=[_stored(), _stored("returns")])

    assert capability.directories == ()
    assert capability.registries == ()
    assert capability._skills is None
    assert sorted(capability.packages) == ["refunds", "returns"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a directory whatever its mode")
def test_an_unreadable_skills_directory_where_the_api_runs_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The process's working directory holds no skills of ours, readable or not."""
    library = tmp_path / "skills"
    (library / "stray").mkdir(parents=True)
    (library / "stray" / "SKILL.md").write_text("---\nname: stray\ndescription: x\n---\n")
    library.chmod(0)
    monkeypatch.chdir(tmp_path)
    try:
        capability = Skills(skills=[_stored()])
    finally:
        library.chmod(0o755)

    assert sorted(capability.packages) == ["refunds"]
