#!/usr/bin/env python3
"""M2 direct knowledge-gap mutation sweep. Faults exist only inside one pytest process."""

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

PLATFORM = "tests/integration/test_authz_matrix_platform.py::test_platform_matrix"
WORKER = "test_worker_rechecks_the_starters_authority_after_enqueue"
NODES = [
    f"{PLATFORM}[M-PLT-072]",
    f"{PLATFORM}[M-PLT-073]",
    f"tests/integration/test_gap_classification_worker_authz.py::{WORKER}",
]
# A mutation must break these particular assertions, not just some unrelated test.
CATCHES = {
    "job_admin_bypass": {
        "test_platform_matrix[M-PLT-072]",
        "test_platform_matrix[M-PLT-073]",
        f"{WORKER}[demoted]",
        # A bypass that restores job admin for KB write must also break the
        # grant-revoked refusal (not only demotion / platform matrix).
        f"{WORKER}[edit_grant_revoked]",
    },
    "skip_execution_recheck": {f"{WORKER}[edit_grant_revoked]"},
}


def pytest_addoption(parser):
    parser.addoption("--gap-mutation", choices=list(CATCHES))


@pytest.fixture(autouse=True)
def gap_mutation(request, monkeypatch):
    """Inject exactly one policy fault for the lifetime of a single test."""
    name = request.config.getoption("--gap-mutation")
    if name is None:
        return
    from app.services.authz import engine
    from app.services.authz.types import Action, Execution

    if name == "job_admin_bypass":
        from app.services.authz import policies

        original_bypass = policies.app_admin_bypass

        def bypass(principal):
            if principal.execution is Execution.JOB:
                return principal.account_is_app_admin
            return original_bypass(principal)

        # Patch both the policies helper and the engine alias (M6 readers use either).
        monkeypatch.setattr(policies, "app_admin_bypass", bypass)
        monkeypatch.setattr(engine, "_admin_bypass", bypass)
    else:
        original_authorize = engine.AuthorizationService.authorize
        allowed = {}

        async def reuse_authorization(service, principal, action, target):
            # Reuse an earlier successful classification decision for the same
            # subject and KB (admission or earlier batch), ignoring revocation.
            key = (
                principal.organization_id,
                principal.subject_id,
                target.knowledge_base_id,
            )
            if (
                action is Action.CLASSIFY_GAPS
                and principal.execution is Execution.JOB
                and key in allowed
            ):
                return allowed[key]
            decision = await original_authorize(service, principal, action, target)
            if action is Action.CLASSIFY_GAPS and decision.allowed:
                allowed[key] = decision
            return decision

        monkeypatch.setattr(engine.AuthorizationService, "authorize", reuse_authorization)


def measure(mutation):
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
            "authz_gap_mutation_sweep",
            f"--junitxml={report}",
            *NODES,
        ]
        if mutation:
            args.extend(["--gap-mutation", mutation])
        run = subprocess.run(args, cwd=BACKEND, env=env, check=False)
        if run.returncode not in (0, 1) or not report.exists():
            raise SystemExit(f"{mutation or 'baseline'}: pytest failed to run")
        cases = {}
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            name = case.attrib["name"]
            if name in cases or case.find("error") is not None or case.find("skipped") is not None:
                raise SystemExit(f"{mutation or 'baseline'}: duplicate, error or skip: {name}")
            cases[name] = case.find("failure") is not None
        if run.returncode != int(any(cases.values())):
            raise SystemExit(f"{mutation or 'baseline'}: pytest exit disagrees with report")
        return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="new report, relative to repository root",
    )
    out = from_root(parser.parse_args().out)
    if out.exists():
        parser.error(f"{out} already exists; choose a fresh report path")
    baseline = measure(None)
    required = set.union(*CATCHES.values()) | {
        "test_platform_matrix[M-PLT-072]",
        f"{WORKER}[unchanged]",
    }
    if not required <= baseline.keys() or any(baseline.values()):
        raise SystemExit("baseline missing required cases or not green")
    results = []
    for mutation, required_failures in CATCHES.items():
        cases = measure(mutation)
        if cases.keys() != baseline.keys():
            raise SystemExit(f"{mutation}: collected tests differ from baseline")
        failed = sorted(name for name, failure in cases.items() if failure)
        outcome = "caught" if required_failures <= set(failed) else "missing_expected_catch"
        results.append({"name": mutation, "outcome": outcome, "failed": failed})
    record = {
        "suite": "m2-direct-knowledge-gaps",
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
    return int(any(item["outcome"] != "caught" for item in results))


if __name__ == "__main__":
    sys.exit(main())
