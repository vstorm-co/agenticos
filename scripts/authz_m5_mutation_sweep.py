#!/usr/bin/env python3
"""M5 named-policy mutation sweep. Faults exist only inside one pytest process.

Breaks membership / API-key issuance / approval person-only / artifact confirm /
notification org-admin policies — not service `if`s — and checks matrix + engine
unit nodes catch each fault.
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

KEYS = "tests/integration/test_authz_matrix_api_keys.py::test_api_keys_matrix"
APPR = "tests/integration/test_authz_matrix_approvals.py::test_approvals_matrix"
ART = "tests/integration/test_authz_matrix_artifacts.py::test_artifacts_matrix"
INVITE = "tests/test_membership_engine.py::test_admin_cannot_invite_owner_role"
LEAVE = "tests/test_membership_engine.py::test_owner_must_transfer_before_leave_when_others_remain"
NOTIFY = "tests/test_authz_decide_m5.py::test_notification_org_admin_content_member_refused"
CONFIRM_UNIT = "tests/test_authz_decide_m5.py::test_artifact_confirm_api_key_refused_not_in_person"

NODES = [
    f"{KEYS}[M-KEY-008]",  # F-901: Viewer app admin cannot issue runs:view
    f"{KEYS}[M-KEY-059]",  # F-901: catalog omits bypass scopes
    f"{APPR}[M-APPR-009]",  # operator with decide cannot approve person-only
    f"{APPR}[M-APPR-010]",  # control: same operator may reject
    f"{APPR}[M-APPR-015]",  # control: person may approve their own
    f"{ART}[M-ART-025]",  # edit grant alone cannot confirm
    f"{ART}[M-ART-026]",  # key cannot confirm page data
    INVITE,
    LEAVE,
    NOTIFY,
    CONFIRM_UNIT,
]

CATCHES = {
    "issuance_widens_grantable": {
        "test_api_keys_matrix[M-KEY-008]",
        "test_api_keys_matrix[M-KEY-059]",
    },
    "person_only_approve_open": {"test_approvals_matrix[M-APPR-009]"},
    "confirm_always_allows": {
        "test_artifacts_matrix[M-ART-025]",
        "test_artifacts_matrix[M-ART-026]",
        "test_artifact_confirm_api_key_refused_not_in_person",
    },
    "invite_ceiling_dropped": {"test_admin_cannot_invite_owner_role"},
    "leave_without_transfer": {"test_owner_must_transfer_before_leave_when_others_remain"},
    "org_admin_gate_open": {"test_notification_org_admin_content_member_refused"},
}


def pytest_addoption(parser):
    parser.addoption("--m5-mutation", choices=list(CATCHES))


@pytest.fixture(autouse=True)
def m5_mutation(request, monkeypatch):
    """Inject exactly one named-policy fault for one pytest process."""
    name = request.config.getoption("--m5-mutation")
    if name is None:
        return

    if name == "issuance_widens_grantable":
        from app.core.permissions import Perm
        from app.services import api_key_policy
        from app.services.authz import policies

        all_perms = frozenset(Perm)

        def all_grantable(**_kwargs):
            return all_perms

        monkeypatch.setattr(api_key_policy, "grantable_scopes", all_grantable)
        monkeypatch.setattr(policies, "grantable_for_issuance", all_grantable)
        return

    if name == "person_only_approve_open":
        from app.services.authz import engine

        monkeypatch.setattr(engine, "may_approve_call", lambda **_kwargs: True)
        return

    if name == "confirm_always_allows":
        from app.services.authz import engine

        monkeypatch.setattr(engine, "may_confirm_page_data", lambda **_kwargs: True)
        return

    if name == "invite_ceiling_dropped":
        from app.services.authz import engine

        monkeypatch.setattr(engine, "may_invite", lambda **_kwargs: True)
        return

    if name == "leave_without_transfer":
        from app.services.authz import engine

        monkeypatch.setattr(engine, "may_leave", lambda **_kwargs: True)
        return

    if name == "org_admin_gate_open":
        from app.services.authz import engine

        monkeypatch.setattr(engine, "org_admin_or_app_admin_visible", lambda **_kwargs: True)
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
            "authz_m5_mutation_sweep",
            f"--junitxml={report}",
            *NODES,
        ]
        if mutation:
            args.extend(["--m5-mutation", mutation])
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
        "test_approvals_matrix[M-APPR-010]",
        "test_approvals_matrix[M-APPR-015]",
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
        "suite": "m5-named-policies",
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
