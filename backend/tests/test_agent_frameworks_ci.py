"""The agent-framework group: Dependabot, the compatibility workflow and its report.

pydantic-ai-slim, pydantic-graph and pydantic-ai-harness pin each other exactly,
so they only move as one tuple. Four declarations have to agree on that: the
Dependabot group and its mirror exclusion, the packages the workflow's `next`
leg upgrades, the test files `make test-agent-frameworks` names, and the package
list `scripts/agent_frameworks_tuple.py` reports. Each disagreement fails
silently - a package proposed alone, a leg that never moves it, a renamed test
file quietly dropped from the set - so each has a test here.
"""

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "agent-frameworks.yml"
DEPENDABOT = REPO_ROOT / ".github" / "dependabot.yml"
MAKEFILE = REPO_ROOT / "Makefile"

_spec = importlib.util.spec_from_file_location(
    "agent_frameworks_tuple_under_test", REPO_ROOT / "scripts" / "agent_frameworks_tuple.py"
)
assert _spec is not None and _spec.loader is not None
report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(report)


def _backend_groups() -> dict[str, dict[str, list[str]]]:
    config = yaml.safe_load(DEPENDABOT.read_text())
    (backend,) = [entry for entry in config["updates"] if entry["directory"] == "/backend"]
    return backend["groups"]


def _workflow_steps() -> list[dict[str, str]]:
    config = yaml.safe_load(WORKFLOW.read_text())
    return config["jobs"]["contracts"]["steps"]


def _matches(pattern: str, name: str) -> bool:
    return name == pattern or (pattern.endswith("*") and name.startswith(pattern[:-1]))


def test_dependabot_groups_every_framework_package() -> None:
    patterns = _backend_groups()["agent-frameworks"]["patterns"]
    for name in report.GROUP:
        assert any(_matches(pattern, name) for pattern in patterns), f"{name} is not grouped"


def test_everything_else_excludes_both_groups_and_monty() -> None:
    groups = _backend_groups()
    excluded = groups["backend-everything-else"]["exclude-patterns"]
    assert excluded == [
        *groups["agent-frameworks"]["patterns"],
        *groups["mcp-server"]["patterns"],
        "pydantic-monty",
    ]


def test_the_workflow_runs_a_locked_and_a_next_leg() -> None:
    config = yaml.safe_load(WORKFLOW.read_text())
    assert config["jobs"]["contracts"]["strategy"]["matrix"]["tuple"] == ["locked", "next"]
    assert config["jobs"]["contracts"]["strategy"]["fail-fast"] is False


@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_adapter_changes_run_the_framework_matrix(event: str) -> None:
    events = yaml.safe_load(WORKFLOW.read_text())[True]  # YAML 1.1 parses "on" as true.
    assert {
        "backend/app/agents/durable_code.py",
        "backend/app/agents/capabilities/guardrails/_capability.py",
        "backend/app/agents/loop_guard.py",
    } <= set(events[event]["paths"])


def test_the_next_leg_upgrades_exactly_the_group() -> None:
    (upgrade,) = [step for step in _workflow_steps() if step.get("if") == "matrix.tuple == 'next'"]
    assert set(re.findall(r"--upgrade-package (\S+)", upgrade["run"])) == set(report.GROUP)


def test_the_workflow_runs_the_make_target_and_names_a_failed_tuple() -> None:
    steps = _workflow_steps()
    assert any(step.get("run") == "make test-agent-frameworks" for step in steps)
    (failed,) = [step for step in steps if step.get("if") == "failure()"]
    assert "steps.tuple.outputs.tuple" in failed["env"]["TUPLE"]


def test_every_framework_test_file_exists() -> None:
    match = re.search(
        r"^AGENT_FRAMEWORK_TESTS := ((?:.*\\\n)*.*)$", MAKEFILE.read_text(), re.MULTILINE
    )
    assert match is not None
    files = match.group(1).replace("\\\n", " ").split()
    assert files, "make test-agent-frameworks names no tests"
    missing = [name for name in files if not (REPO_ROOT / "backend" / name).is_file()]
    assert not missing, f"make test-agent-frameworks names files that do not exist: {missing}"


LOCK = """
version = 1

[[package]]
name = "pydantic-ai-slim"
version = "2.77.0"

[[package]]
name = "pydantic-ai-harness"
version = "0.77.0"

[[package]]
name = "httpx"
version = "0.28.1"
"""


def test_locked_versions_reads_only_the_tuple() -> None:
    assert report.locked_versions(LOCK) == {
        "pydantic-ai-slim": "2.77.0",
        "pydantic-ai-harness": "0.77.0",
    }


@pytest.mark.parametrize(
    ("tested", "newest", "behind"),
    [("2.77.0", "2.81.0", True), ("2.81.0", "2.81.0", False), ("2.81.0", None, False)],
)
def test_a_row_is_behind_only_when_a_newer_release_is_known(
    tested: str, newest: str | None, behind: bool
) -> None:
    assert report.Row("pydantic-ai-slim", "2.77.0", tested, newest).behind is behind


def test_the_summary_marks_a_package_left_behind_and_an_unknown_newest() -> None:
    rows = [
        report.Row("pydantic-ai-slim", "2.77.0", "2.77.0", "2.81.0"),
        report.Row("pydantic-ai-skills", "2.1.3", "2.1.3", None),
    ]
    table = report.summary_table("next", rows)
    assert "| `pydantic-ai-slim` | 2.77.0 | 2.77.0 | 2.81.0 ⚠ |" in table
    assert "| `pydantic-ai-skills` | 2.1.3 | 2.1.3 | unknown |" in table
    assert report.tuple_line(rows) == "pydantic-ai-slim 2.77.0, pydantic-ai-skills 2.1.3"


def test_with_constraint_adds_the_requirement_to_the_uv_constraints() -> None:
    pyproject = '[tool.uv]\nconstraint-dependencies = ["opentelemetry-api>=1.45.2"]\n'
    assert report.with_constraint(pyproject, "pydantic-ai-harness>=0.81.0") == (
        '[tool.uv]\nconstraint-dependencies = ["pydantic-ai-harness>=0.81.0", "opentelemetry-api>=1.45.2"]\n'
    )


def test_with_constraint_refuses_a_project_with_no_constraint_list() -> None:
    with pytest.raises(ValueError, match="constraint-dependencies"):
        report.with_constraint("[tool.uv]\n", "pydantic-ai-harness>=0.81.0")


def test_the_real_pyproject_accepts_a_constraint() -> None:
    pyproject = (REPO_ROOT / "backend" / "pyproject.toml").read_text()
    assert '"pydantic-ai-harness>=9.0.0"' in report.with_constraint(
        pyproject, "pydantic-ai-harness>=9.0.0"
    )


def test_a_package_left_behind_warns_with_the_resolver_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[str] = []

    def reason(_project: Path, requirement: str) -> str:
        asked.append(requirement)
        return "fastmcp>=4.2.6 and pydantic-ai-slim[mcp]>=2.78 are incompatible"

    monkeypatch.setattr(report, "resolver_reason", reason)
    rows = [
        report.Row("pydantic-ai-harness", "0.77.0", "0.77.0", "0.81.0"),
        report.Row("pydantic-ai-skills", "2.1.3", "2.1.3", "2.1.3"),
        report.Row("pydantic-monty", "1.7.0", "1.7.0", "1.8.0"),
    ]
    section, warnings = report.blocked_section(tmp_path, rows)
    assert asked == ["pydantic-ai-harness>=0.81.0"]
    assert "pydantic-ai-slim[mcp]>=2.78 are incompatible" in section
    assert len(warnings) == 1
    assert warnings[0].startswith("pydantic-ai-harness 0.81.0 is published but did not resolve")


def test_a_tuple_at_the_newest_release_reports_nothing_blocked(tmp_path: Path) -> None:
    rows = [report.Row("pydantic-ai-harness", "0.81.0", "0.81.0", "0.81.0")]
    assert report.blocked_section(tmp_path, rows) == ("", [])
