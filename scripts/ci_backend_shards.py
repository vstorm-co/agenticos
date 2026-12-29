"""Distribute complete test files and refuse incomplete backend coverage evidence."""

import argparse
import json
import math
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree


def _test_files(root: Path) -> list[str]:
    return [
        path.relative_to(root).as_posix()
        for path in (root / "tests").rglob("*.py")
        if path.name.startswith("test_") or path.name.endswith("_test.py")
    ]


def _timings_path(root: Path) -> Path:
    return root.parent / "scripts/backend_test_timings.json"


def _load_timings(path: Path) -> dict[str, float]:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"), parse_int=float)
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        raise TypeError(f"Expected a mapping of test files to seconds in {path}")
    entries: dict[str, object] = raw
    timings: dict[str, float] = {}
    for name, seconds in entries.items():
        if not isinstance(seconds, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"Invalid duration for {name} in {path}")
        timings[name] = seconds
    return timings


def partition(root: Path, count: int) -> list[list[str]]:
    """Assign every pytest-default test file once, balancing by measured runtime."""
    if count < 1:
        raise ValueError("Shard count must be positive")
    sizes = {name: (root / name).stat().st_size for name in _test_files(root)}
    timings = _load_timings(_timings_path(root))
    measured = sizes.keys() & timings.keys()
    measured_bytes = sum(sizes[name] for name in measured)
    if measured_bytes:
        rate = math.fsum(timings[name] for name in measured) / measured_bytes
        weights = {name: timings.get(name, size * rate) for name, size in sizes.items()}
    else:
        weights = {name: float(size) for name, size in sizes.items()}

    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for name in sorted(weights, key=lambda name: (-weights[name], name)):
        index = min(range(count), key=lambda candidate: loads[candidate])
        shards[index].append(name)
        loads[index] += weights[name]
    # Integration paths must stay adjacent so pytest retains their conftest.
    return [sorted(shard) for shard in shards]


def run_shard(root: Path, index: int, count: int) -> int:
    """Measure a subset without applying a partial-suite coverage threshold."""
    if not 1 <= index <= count:
        raise ValueError("Shard index must be between 1 and count")
    files = partition(root, count)[index - 1]
    if not files:
        raise ValueError("Refusing an empty shard")
    reports = root / "coverage-data"
    reports.mkdir(exist_ok=True)
    destination = reports / f".coverage.{index}"
    destination.unlink(missing_ok=True)
    (root / ".coverage").unlink(missing_ok=True)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *files,
            "-v",
            "--cov=app",
            "--cov-report=",
            "--cov-fail-under=0",
            "-n",
            "auto",
            "--maxprocesses",
            "4",
            # A larger chunk lets each worker queue hundreds of tests ahead, so
            # consecutive slow ones, such as `tests/test_migrations.py`, land on
            # one worker while the others finish and sit idle.
            "--maxschedchunk",
            "1",
            "--durations=30",
            f"--junitxml={reports / f'junit-{index}.xml'}",
        ],
        cwd=root,
        check=False,
    )
    coverage = root / ".coverage"
    if coverage.exists():
        shutil.move(coverage, destination)
    return result.returncode


def check_reports(root: Path, count: int) -> None:
    """Require exactly one nonempty, readable coverage database per shard."""
    from coverage import CoverageData

    if count < 1:
        raise ValueError("Shard count must be positive")
    folder = root / "coverage-data"
    expected = {folder / f".coverage.{index}" for index in range(1, count + 1)}
    if set(folder.glob(".coverage.*")) != expected:
        raise ValueError("Missing or unexpected backend coverage shards")
    for path in sorted(expected):
        data = CoverageData(basename=str(path))
        data.read()
        if not data.measured_files():
            raise ValueError(f"Empty coverage shard: {path.name}")


def refresh_timings(root: Path, reports_dir: Path, count: int) -> None:
    """Replace the timing manifest after validating all downloaded JUnit reports."""
    if count < 1:
        raise ValueError("Shard count must be positive")
    expected = {f"junit-{index}.xml" for index in range(1, count + 1)}
    reports = sorted(path for path in reports_dir.rglob("junit-*.xml") if path.is_file())
    if len(reports) != count or {path.name for path in reports} != expected:
        raise ValueError("Missing, duplicate or unexpected backend JUnit reports")

    files = set(_test_files(root))
    modules: defaultdict[str, list[str]] = defaultdict(list)
    for name in files:
        modules[name.removesuffix(".py").replace("/", ".")].append(name)

    timings: defaultdict[str, list[float]] = defaultdict(list)
    for report in reports:
        # The inputs are pytest JUnit reports downloaded from a trusted main run.
        cases = ElementTree.parse(report).findall(".//testcase")  # noqa: S314
        if not cases:
            raise ValueError(f"No test cases in {report}")
        for case in cases:
            name = case.get("file")
            if name is None:
                classname = case.get("classname", "")
                matches: list[str] = []
                # Pytest uses the dotted path followed by any enclosing classes.
                while classname:
                    matches.extend(modules.get(classname, ()))
                    classname = classname.rpartition(".")[0]
                if len(matches) != 1:
                    raise ValueError(
                        f"Expected one test file for classname {case.get('classname')!r} in {report}"
                    )
                name = matches[0]
            elif name not in files:
                raise ValueError(f"Unknown test file {name!r} in {report}")
            try:
                seconds = float(case.get("time", ""))
            except ValueError as exc:
                raise ValueError(f"Invalid testcase time for {name} in {report}") from exc
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError(f"Invalid testcase time for {name} in {report}")
            timings[name].append(seconds)

    totals = {name: math.fsum(seconds) for name, seconds in timings.items()}
    destination = _timings_path(root)
    with TemporaryDirectory(dir=destination.parent) as temporary:
        output = Path(temporary) / destination.name
        output.write_text(json.dumps(totals, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        output.replace(destination)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "check-reports", "refresh-timings"))
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--index", type=int, default=1)
    parser.add_argument("--reports-dir", type=Path)
    args = parser.parse_args()
    root = Path.cwd()
    if args.command == "run":
        return run_shard(root, args.index, args.count)
    if args.command == "refresh-timings":
        if args.reports_dir is None:
            parser.error("refresh-timings requires --reports-dir")
        refresh_timings(root, args.reports_dir, args.count)
    else:
        check_reports(root, args.count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
