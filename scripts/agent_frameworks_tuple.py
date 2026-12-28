"""Name the agent-framework tuple a CI leg tests, and why a newer one is not it.

Run from `backend/` by `.github/workflows/agent-frameworks.yml`, after the leg has
installed its tuple:

    uv run --no-sync python ../scripts/agent_frameworks_tuple.py <locked|next>

It reads the versions `uv.lock` resolved for the agent-framework group, looks up the
newest release of each on PyPI, and writes a table to the job summary and the tuple
to the step's `tuple` output, which the failure annotation repeats. On the `next`
leg, a package the lock could not move to its newest release is a warning: for each
one it asks the resolver to require that release in a throwaway copy of the
project, and puts the resolver's explanation - which pin blocks which package - in
the summary.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from packaging.version import Version

# Slim pins pydantic-graph exactly and Harness pins slim exactly, so these three
# resolve together or not at all; Skills depends on both. Monty is shown but held
# at its exact pin: a Monty move has to account for paused Code Mode checkpoints.
GROUP = ("pydantic-ai-slim", "pydantic-graph", "pydantic-ai-harness", "pydantic-ai-skills")
SHOWN = (*GROUP, "pydantic-monty")
PYPI = "https://pypi.org/pypi/{name}/json"
CONSTRAINTS = re.compile(r"^constraint-dependencies = \[", re.MULTILINE)


@dataclass(frozen=True)
class Row:
    """One package of the tuple: what the repository locks, tests and could have."""

    name: str
    locked: str
    tested: str
    newest: str | None

    @property
    def behind(self) -> bool:
        return self.newest is not None and Version(self.tested) < Version(self.newest)


def locked_versions(lock_text: str) -> dict[str, str]:
    """The version `uv.lock` resolved for each package of the tuple."""
    packages = tomllib.loads(lock_text).get("package", [])
    return {p["name"]: p["version"] for p in packages if p["name"] in SHOWN}


def newest_release(name: str) -> str | None:
    """The newest release PyPI lists for `name`, or None when it cannot be read."""
    try:
        with urllib.request.urlopen(PYPI.format(name=name), timeout=20) as response:  # noqa: S310
            return str(json.load(response)["info"]["version"])
    except OSError, ValueError, KeyError:
        return None


def tuple_line(rows: list[Row]) -> str:
    return ", ".join(f"{row.name} {row.tested}" for row in rows)


def summary_table(leg: str, rows: list[Row]) -> str:
    lines = [
        f"### Agent frameworks: the {leg} tuple",
        "",
        "| Package | Locked | Tested | Newest on PyPI |",
        "|---|---|---|---|",
    ]
    for row in rows:
        newest = row.newest or "unknown"
        mark = " ⚠" if row.behind else ""
        lines.append(f"| `{row.name}` | {row.locked} | {row.tested} | {newest}{mark} |")
    return "\n".join(lines) + "\n"


def with_constraint(pyproject: str, requirement: str) -> str:
    """`pyproject` with `requirement` added to `[tool.uv]` constraint-dependencies."""
    if not CONSTRAINTS.search(pyproject):
        raise ValueError("no constraint-dependencies list in pyproject.toml")
    return CONSTRAINTS.sub(f'constraint-dependencies = ["{requirement}", ', pyproject, count=1)


def resolver_reason(project: Path, requirement: str) -> str:
    """What the resolver says when this project must also satisfy `requirement`."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch)
        for name in ("pyproject.toml", "uv.lock", ".python-version"):
            if (project / name).exists():
                shutil.copy(project / name, copy / name)
        pyproject = copy / "pyproject.toml"
        pyproject.write_text(with_constraint(pyproject.read_text(), requirement))
        result = subprocess.run(
            ["uv", "lock", "--directory", str(copy)],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode == 0:
        return f"`{requirement}` resolves on its own; the upgrade did not select it."
    return result.stderr.strip()


def blocked_section(project: Path, rows: list[Row]) -> tuple[str, list[str]]:
    """The summary text and the warnings for every grouped package left behind."""
    sections: list[str] = []
    warnings: list[str] = []
    for row in rows:
        if row.name not in GROUP or not row.behind:
            continue
        requirement = f"{row.name}>={row.newest}"
        warnings.append(
            f"{row.name} {row.newest} is published but did not resolve with this lock; "
            f"tested {row.tested}. The run summary has the resolver's reason."
        )
        reason = resolver_reason(project, requirement)
        sections.append(f"#### `{requirement}`\n\n```\n{reason}\n```\n")
    if not sections:
        return "", warnings
    return "\n### Why the newest release is not tested\n\n" + "\n".join(sections), warnings


def main(leg: str) -> None:
    project = Path.cwd()
    tested = locked_versions((project / "uv.lock").read_text())
    committed = subprocess.run(
        ["git", "show", "HEAD:backend/uv.lock"], capture_output=True, text=True, check=True
    ).stdout
    locked = locked_versions(committed)
    rows = [
        Row(name, locked.get(name, "-"), tested[name], newest_release(name))
        for name in SHOWN
        if name in tested
    ]
    summary = summary_table(leg, rows)
    for row in rows:
        if row.newest is None:
            print(f"::warning title=Agent frameworks ({leg})::PyPI did not answer for {row.name}")
    if leg == "next":
        section, warnings = blocked_section(project, rows)
        summary += section
        for warning in warnings:
            print(f"::warning title=Agent frameworks (next)::{warning}")
    print(summary)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a") as handle:
            handle.write(summary)
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a") as handle:
            handle.write(f"tuple={tuple_line(rows)}\n")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"locked", "next"}:
        sys.exit("usage: agent_frameworks_tuple.py <locked|next>")
    main(sys.argv[1])
