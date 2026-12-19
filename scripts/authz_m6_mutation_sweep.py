#!/usr/bin/env python3
"""M6 thin-reader / bypass mutation sweep. Faults exist only inside one pytest process.

Breaks `app_admin_bypass` and `holds_permission` — not construction-time flags or
service `if`s — and checks policy unit nodes catch each fault. Expand nodes as
more thin readers migrate onto `PrincipalService.holds`.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from authz_mutation_sweep import BACKEND, TEST_DB_DEFAULTS, from_root, git
from defusedxml import ElementTree

POLICIES = "tests/test_authz_policies.py"
HOLDS_JOB = f"{POLICIES}::test_holds_uses_engine_bypass_not_construction_flag"
HOLDS_ANON = f"{POLICIES}::test_holds_anonymous_is_false"
SESSION_BYPASS = f"{POLICIES}::test_session_app_admin_gets_bypass"
JOB_BYPASS = f"{POLICIES}::test_job_never_gets_bypass"
KEY_BYPASS = f"{POLICIES}::test_key_needs_deployment_admin_for_bypass"

NODES = [
    HOLDS_JOB,
    HOLDS_ANON,
    SESSION_BYPASS,
    JOB_BYPASS,
    KEY_BYPASS,
]

CATCHES = {
    # Tests must call through `policies.*` (or PrincipalService.holds); a direct
    # `from policies import app_admin_bypass` binding is not monkeypatched.
    "bypass_always_true": {
        "test_holds_uses_engine_bypass_not_construction_flag",
        "test_job_never_gets_bypass",
    },
    # Anonymous short-circuits before holds_permission; keep HOLDS_ANON as a
    # baseline control that this mutation must not disturb.
    "holds_always_true": {
        "test_holds_uses_engine_bypass_not_construction_flag",
    },
}


def pytest_addoption(parser):
    parser.addoption("--m6-mutation", choices=list(CATCHES))


@pytest.fixture(autouse=True)
def m6_mutation(request, monkeypatch):
    """Inject exactly one named-policy fault for one pytest process."""
    name = request.config.getoption("--m6-mutation")
    if name is None:
        return

    if name == "bypass_always_true":
        from app.services.authz import policies

        monkeypatch.setattr(policies, "app_admin_bypass", lambda _principal: True)
        return

    if name == "holds_always_true":
        from app.services.authz import policies

        monkeypatch.setattr(policies, "holds_permission", lambda *_args, **_kwargs: True)
        return

    raise AssertionError(f"unknown mutation {name}")


def measure(mutation: str | None) -> dict[str, bool]:
    env = {**TEST_DB_DEFAULTS, **os.environ}
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).parent.resolve()), env.get("PYTHONPATH", "")]
    )
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        args = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--no-cov",
            "-n0",
            "-p",
            "no:randomly",
            "-p",
            "authz_m6_mutation_sweep",
            f"--junitxml={report}",
            *NODES,
        ]
        if mutation:
            args.extend(["--m6-mutation", mutation])
        run = subprocess.run(args, cwd=BACKEND, env=env, check=False)
        if run.returncode not in (0, 1) or not report.exists():
            raise SystemExit(f"{mutation or 'baseline'}: pytest failed to run")
        cases: dict[str, bool] = {}
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            name = case.attrib["name"]
            if name in cases or case.find("error") is not None or case.find("skipped") is not None:
                raise SystemExit(f"{mutation or 'baseline'}: duplicate, error or skip: {name}")
            cases[name] = case.find("failure") is not None
        if run.returncode != int(any(cases.values())):
            raise SystemExit(f"{mutation or 'baseline'}: pytest exit disagrees with report")
        return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = from_root(parser.parse_args().out)
    if out.exists():
        parser.error(f"{out} already exists; choose a fresh report path")
    baseline = measure(None)
    required = set.union(*CATCHES.values()) | {
        "test_session_app_admin_gets_bypass",
    }
    if not required <= baseline.keys() or any(baseline.values()):
        failed = sorted(name for name, failure in baseline.items() if failure)
        missing = sorted(required - baseline.keys())
        raise SystemExit(
            f"baseline missing required cases or not green; failed={failed} missing={missing}"
        )
    results = []
    for mutation, required_failures in CATCHES.items():
        cases = measure(mutation)
        if cases.keys() != baseline.keys():
            raise SystemExit(f"{mutation}: collected tests differ from baseline")
        failed = sorted(name for name, failure in cases.items() if failure)
        outcome = "caught" if required_failures <= set(failed) else "missing_expected_catch"
        results.append({"name": mutation, "outcome": outcome, "failed": failed})
    record = {
        "suite": "m6-thin-readers-bypass",
        "commit": git("rev-parse", "HEAD").stdout.strip(),
        "worktree_changes": git(
            "status",
            "--short",
            "--",
            "backend",
            "docs/plans/authz/m0",
            "scripts/authz*",
        ).stdout.splitlines(),
        "pytest_nodes": NODES,
        "baseline_passed": sorted(baseline),
        "mutations": results,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x") as stream:
        stream.write(json.dumps(record, indent=2) + "\n")
    print(f"wrote {out}")
    for item in results:
        print(f"  {item['name']}: {item['outcome']} failed={item['failed']}")
    return int(any(item["outcome"] != "caught" for item in results))


if __name__ == "__main__":
    sys.exit(main())
