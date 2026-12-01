"""The downloadable refusal list stays complete without overflowing the CI summary."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("count", "parameter_repeats"), [(5000, 35), (30000, 1)])
def test_large_refusal_report_keeps_the_artifact_and_bounds_the_summary(
    tmp_path: Path, count: int, parameter_repeats: int
) -> None:
    backend = tmp_path / "backend"
    backend.mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()
    collector = tools / "uv"
    collector.write_text('#!/bin/sh\ncat "$SECURITY_FIXTURE"\n')
    collector.chmod(0o755)
    cases = [
        f"tests/test_refusal.py::test_case_{index:05d}[{'long-parameter-' * parameter_repeats}]"
        for index in range(count)
    ]
    fixture = tmp_path / "collected.txt"
    fixture.write_text("\n".join(reversed(cases)) + f"\n{count} tests collected\n")
    assert fixture.stat().st_size > 1024 * 1024
    summary = tmp_path / "summary.md"
    summary.write_text("Earlier diagnostics\n")
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "SECURITY_FIXTURE": str(fixture),
        "GITHUB_STEP_SUMMARY": str(summary),
        "LC_ALL": "C",
    }

    make = shutil.which("make")
    bash = shutil.which("bash")
    assert make is not None
    assert bash is not None
    subprocess.run(
        [
            make,
            "--no-print-directory",
            "-f",
            str(REPO_ROOT / "Makefile"),
            f"SHELL={bash}",
            ".SHELLFLAGS=-e -o pipefail -c",
            "security-report",
        ],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert (backend / "security-tests.txt").read_text().splitlines() == cases
    report = summary.read_text()
    assert report.startswith("Earlier diagnostics\n## Security refusal tests")
    assert f"{count} tests carry the security marker" in report
    assert "download the security-tests artifact (security-tests.txt)" in report
    assert cases[0] in report
    assert cases[-1] not in report
    assert report.endswith("```\n\n</details>\n")
    assert summary.stat().st_size < 34 * 1024
