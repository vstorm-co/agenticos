"""Complete test-file distribution and real merged coverage retain the gate."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest
import yaml
from coverage import CoverageData
from coverage.exceptions import DataError

ROOT = Path(__file__).resolve().parents[2]
make_path = shutil.which("make")
assert make_path is not None
MAKE: Final[str] = make_path
spec = importlib.util.spec_from_file_location(
    "ci_backend_shards", ROOT / "scripts/ci_backend_shards.py"
)
assert spec is not None and spec.loader is not None
shards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shards)


def test_partition_is_complete_disjoint_and_deterministic(tmp_path: Path) -> None:
    files = {
        "tests/test_a.py",
        "tests/api/test_b.py",
        "tests/integration/test_c.py",
        "tests/d_test.py",
    }
    for name in files | {"tests/conftest.py", "tests/helpers.py"}:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# test source\n" * len(name))
    first = shards.partition(tmp_path, 3)
    assert first == shards.partition(tmp_path, 3)
    flat = [path for shard in first for path in shard]
    assert set(flat) == files
    assert len(flat) == len(files)
    assert all(shard == sorted(shard) for shard in first)


@pytest.mark.parametrize(
    "unmeasured_size,expected",
    [
        (300, [["tests/test_a.py"], ["tests/test_b.py", "tests/test_c.py"]]),
        (1200, [["tests/test_c.py"], ["tests/test_a.py", "tests/test_b.py"]]),
    ],
)
def test_measured_runtime_and_scaled_size_fallback(
    tmp_path: Path, unmeasured_size: int, expected: list[list[str]]
) -> None:
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    for name, size in {"a": 100, "b": 900, "c": unmeasured_size}.items():
        (backend / f"tests/test_{name}.py").write_bytes(b" " * size)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/backend_test_timings.json").write_text(
        '{"tests/test_a.py": 9, "tests/test_b.py": 1}'
    )

    assert shards.partition(backend, 2) == expected


def test_a_shard_hands_its_workers_one_test_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any larger chunk lets one worker queue a whole file of slow tests."""
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    (backend / "tests/test_a.py").write_text("def test_a() -> None: ...\n")
    commands: list[list[str]] = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(shards.subprocess, "run", run)

    assert shards.run_shard(backend, 1, 1) == 0
    (command,) = commands
    assert command[command.index("--maxschedchunk") + 1] == "1"


def test_deleted_files_do_not_contribute_to_the_fallback_rate(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    (backend / "tests/test_a.py").write_bytes(b" " * 100)
    (backend / "tests/test_b.py").write_bytes(b" " * 50)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/backend_test_timings.json").write_text(
        '{"tests/test_a.py": 2, "tests/test_deleted.py": 1000}'
    )

    assert shards.partition(backend, 2) == [["tests/test_a.py"], ["tests/test_b.py"]]


def test_refresh_timings_sums_cases_from_all_shards(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    (backend / "tests/integration").mkdir(parents=True)
    (backend / "tests/integration/test_nested.py").touch()
    (backend / "tests/test_a.py").touch()
    (tmp_path / "scripts").mkdir()
    reports = tmp_path / "reports"
    for index, cases in enumerate(
        [
            '<testcase classname="tests.test_a" name="test_a[one]" time="1.25"/>'
            '<testcase classname="tests.test_a" name="test_a[two]" time="0.75"/>',
            '<testcase classname="tests.integration.test_nested.TestNested" name="test_method" time="3"/>'
            '<testcase file="tests/test_a.py" name="test_legacy" time="0.5"/>',
        ],
        start=1,
    ):
        directory = reports / f"backend-shard-{index}"
        directory.mkdir(parents=True)
        (directory / f"junit-{index}.xml").write_text(
            f"<testsuites><testsuite>{cases}</testsuite></testsuites>"
        )

    result = subprocess.run(
        [
            sys.executable,
            "-S",
            str(ROOT / "scripts/ci_backend_shards.py"),
            "refresh-timings",
            "--reports-dir",
            str(reports),
            "--count",
            "2",
        ],
        cwd=backend,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    timings = json.loads((tmp_path / "scripts/backend_test_timings.json").read_text())
    assert list(timings.items()) == [
        ("tests/integration/test_nested.py", 3.0),
        ("tests/test_a.py", 2.5),
    ]


@pytest.mark.parametrize("problem", ["missing", "duplicate", "extra", "empty"])
def test_incomplete_timing_reports_do_not_replace_manifest(tmp_path: Path, problem: str) -> None:
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    (backend / "tests/test_a.py").touch()
    (tmp_path / "scripts").mkdir()
    manifest = tmp_path / "scripts/backend_test_timings.json"
    previous = '{"tests/test_a.py": 2}'
    manifest.write_text(previous)
    reports = tmp_path / "reports"
    reports.mkdir()
    valid = '<testsuite><testcase classname="tests.test_a" time="1"/></testsuite>'
    (reports / "junit-1.xml").write_text(valid)
    if problem != "missing":
        (reports / "junit-2.xml").write_text("<testsuite/>" if problem == "empty" else valid)
    if problem == "extra":
        (reports / "junit-3.xml").write_text(valid)
    if problem == "duplicate":
        (reports / "duplicate").mkdir()
        (reports / "duplicate/junit-1.xml").write_text(valid)

    with pytest.raises(ValueError, match=r"JUnit reports|No test cases"):
        shards.refresh_timings(backend, reports, 2)

    assert manifest.read_text() == previous


@pytest.mark.parametrize(
    "attributes,error",
    [
        ('classname="tests.test_ab" time="1"', "Expected one test file"),
        ('classname="tests.test_a.test_b" time="1"', "Expected one test file"),
        ('file="tests/test_unknown.py" time="1"', "Unknown test file"),
        ('classname="tests.test_a"', "Invalid testcase time"),
        ('classname="tests.test_a" time="-1"', "Invalid testcase time"),
        ('classname="tests.test_a" time="NaN"', "Invalid testcase time"),
        ('classname="tests.test_a" time="inf"', "Invalid testcase time"),
    ],
)
def test_invalid_timing_cases_do_not_replace_manifest(
    tmp_path: Path, attributes: str, error: str
) -> None:
    backend = tmp_path / "backend"
    (backend / "tests/test_a").mkdir(parents=True)
    (backend / "tests/test_a.py").touch()
    (backend / "tests/test_a/test_b.py").touch()
    (tmp_path / "scripts").mkdir()
    manifest = tmp_path / "scripts/backend_test_timings.json"
    previous = '{"tests/test_a.py": 2}'
    manifest.write_text(previous)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "junit-1.xml").write_text(f"<testsuite><testcase {attributes}/></testsuite>")

    with pytest.raises(ValueError, match=error):
        shards.refresh_timings(backend, reports, 1)

    assert manifest.read_text() == previous


@pytest.mark.parametrize("index,count", [(0, 4), (5, 4), (1, 0), (1, -1), (1, 4)])
def test_invalid_or_empty_shards_cannot_report_success(
    tmp_path: Path, index: int, count: int
) -> None:
    with pytest.raises(ValueError):
        shards.run_shard(tmp_path, index, count)


@pytest.mark.parametrize("problem", ["missing", "extra", "empty", "corrupt"])
def test_incomplete_coverage_evidence_is_refused(tmp_path: Path, problem: str) -> None:
    folder = tmp_path / "coverage-data"
    folder.mkdir()
    for index in range(1, 5):
        data = CoverageData(basename=str(folder / f".coverage.{index}"))
        data.add_lines({"app/module.py": {1}})
        data.write()
    path = folder / ".coverage.4"
    if problem == "missing":
        path.unlink()
    elif problem == "extra":
        shutil.copy(path, folder / ".coverage.5")
    else:
        path.write_text("" if problem == "empty" else "invalid coverage data")
    with pytest.raises((ValueError, DataError)):
        shards.check_reports(tmp_path, 4)


@pytest.mark.parametrize("uncovered", [False, True])
def test_real_shards_combine_before_the_unchanged_gate(tmp_path: Path, uncovered: bool) -> None:
    shutil.copy(ROOT / "Makefile", tmp_path / "Makefile")
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/ci_backend_shards.py", tmp_path / "scripts")
    (tmp_path / "scripts/backend_test_timings.json").write_text(
        json.dumps({f"tests/test_module{index}.py": index + 1 for index in range(4)})
    )
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    (backend / "app").mkdir()
    (backend / "app/__init__.py").write_text("")
    for index in range(4):
        (backend / f"app/module{index}.py").write_text(f"def value():\n    return {index}\n")
        (backend / f"tests/test_module{index}.py").write_text(
            f"from app.module{index} import value\ndef test_value():\n    assert value() == {index}\n"
        )
    if uncovered:
        with (backend / "app/module0.py").open("a") as stream:
            stream.write("def uncovered():\n    return -1\n")
    (backend / "pyproject.toml").write_text(
        '[project]\nname="shard-contract"\nversion="0.0.0"\n'
        '[tool.pytest.ini_options]\npythonpath=["."]\n'
        '[tool.coverage.run]\nrelative_files=true\ninclude=["app/**"]\nbranch=true\n'
        "[tool.coverage.report]\nfail_under=100\n"
    )
    env = {
        **os.environ,
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "UV_NO_SYNC": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_cov.plugin,xdist.plugin",
        "PYTEST_XDIST_AUTO_NUM_WORKERS": "1",
    }
    for index in range(1, 5):
        run = subprocess.run(
            [MAKE, "test-backend-shard", "TEST_DB=external", f"BACKEND_SHARD={index}"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
        )
        assert run.returncode == 0, run.stdout + run.stderr
    result = subprocess.run(
        [MAKE, "test-backend-merge"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is not uncovered, result.stdout + result.stderr
    assert (backend / "coverage.xml").exists()


@pytest.mark.parametrize("status", ["failure", "cancelled", "skipped", "", "success"])
def test_aggregate_refuses_failed_or_skipped_shards(status: str) -> None:
    result = subprocess.run(
        [MAKE, "test-backend-jobs-check"],
        cwd=ROOT,
        env={**os.environ, "TESTS": status},
        capture_output=True,
    )
    assert (result.returncode == 0) is (status == "success")


def test_backend_shards_have_independent_services_and_fail_closed_aggregate() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    jobs = workflow["jobs"]
    assert jobs["backend-shards"]["strategy"]["matrix"]["shard"] == [1, 2, 3, 4]
    assert jobs["backend-shards"]["strategy"]["fail-fast"] is False
    assert set(jobs["backend-shards"]["services"]) == {"postgres", "redis"}
    assert "backend-shards" in jobs["test"]["needs"]
    assert "!cancelled()" in jobs["test"]["if"]
    steps = jobs["test"]["steps"]
    names = [step.get("name") for step in steps]
    assert names.index("Require every backend shard to have succeeded") < names.index(
        "Apply the unchanged coverage gate to the complete backend suite"
    )


@pytest.mark.parametrize("filename", ["ci.yml", "codeql.yml"])
def test_leaving_draft_starts_heavy_checks_and_returning_cancels_them(filename: str) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text())
    assert set(workflow[True]["pull_request"]["types"]) >= {
        "opened",
        "synchronize",
        "reopened",
        "ready_for_review",
        "converted_to_draft",
    }
    jobs = (
        [
            "backend-shards",
            "test",
            "frontend-shards",
            "build-frontend",
            "test-frontend",
            "e2e-shards",
            "e2e",
            "docs",
        ]
        if filename == "ci.yml"
        else ["analyze"]
    )
    for name in jobs:
        assert (
            "(github.event_name != 'pull_request' || !github.event.pull_request.draft)"
            in workflow["jobs"][name]["if"]
        )
    assert (
        workflow["concurrency"]["cancel-in-progress"]
        == "${{ github.event_name == 'pull_request' }}"
    )
    if filename == "ci.yml":
        for name in ("lint", "lint-frontend", "security"):
            assert "draft" not in workflow["jobs"][name].get("if", "")
