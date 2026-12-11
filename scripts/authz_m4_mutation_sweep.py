#!/usr/bin/env python3
"""M4 live-vs-deferred credential mutation sweep. Faults exist only inside one pytest process."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest
from authz_mutation_sweep import BACKEND, TEST_DB_DEFAULTS, from_root, git
from defusedxml import ElementTree

AGENTS = "tests/integration/test_authz_matrix_agents.py::test_agents_matrix"
RUNS = "tests/integration/test_authz_matrix_runs.py::test_runs_matrix"
WORKFLOWS = "tests/integration/test_authz_matrix_workflows.py::test_workflows_matrix"
CHANNELS = "tests/integration/test_authz_matrix_channels_widgets.py::test_channels_widgets_matrix"

NODES = [
    f"{AGENTS}[M-AGT-042]",  # HTTP admin control for F-106
    f"{AGENTS}[M-AGT-043]",  # live socket carries bypass (F-106)
    f"{RUNS}[M-RUN-108]",  # demoted deferred control
    f"{RUNS}[M-RUN-109]",  # deferred without bypass (F-107)
    f"{WORKFLOWS}[M-WF-031]",  # deferred workflow without bypass (F-107)
    f"{WORKFLOWS}[M-WF-064]",  # deferred key without deployment:admin (F-108)
    f"{CHANNELS}[M-CHN-035]",  # channel without bypass (F-646 control)
]
CATCHES = {
    "drop_live_socket_bypass": {"test_agents_matrix[M-AGT-043]"},
    "give_deferred_member_bypass": {
        "test_runs_matrix[M-RUN-109]",
        "test_workflows_matrix[M-WF-031]",
    },
    "restore_deferred_key_deployment_admin": {"test_workflows_matrix[M-WF-064]"},
}


def pytest_addoption(parser):
    parser.addoption("--m4-mutation", choices=list(CATCHES))


@pytest.fixture(autouse=True)
def m4_mutation(request, monkeypatch):
    """Inject exactly one live/deferred credential fault for one pytest process."""
    name = request.config.getoption("--m4-mutation")
    if name is None:
        return

    if name == "drop_live_socket_bypass":
        from app.services import agent_chat

        original = agent_chat.ChatAgentRunner._context

        async def without_bypass(self, user, organization_id):
            ctx = await original(self, user, organization_id)
            return replace(ctx, is_app_admin=False)

        monkeypatch.setattr(agent_chat.ChatAgentRunner, "_context", without_bypass)
        return

    if name == "give_deferred_member_bypass":
        from app.repositories import member_repo, user_repo
        from app.services.authz import principals

        async def deferred_with_bypass(self, *, organization_id, user_id):
            member = await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=user_id
            )
            user = await user_repo.get_by_id(self.db, user_id) if member is not None else None
            if member is None or user is None:
                return None
            return principals.PrincipalService._context(
                user_id=user_id,
                organization_id=organization_id,
                role=member.role,
                app_admin=user.is_app_admin,
            )

        original_workflow = principals.PrincipalService.for_workflow_dispatch

        async def workflow_force_admin(self, run):
            auth = await original_workflow(self, run)
            user = await user_repo.get_by_id(self.db, auth.user_id)
            if user is not None and user.is_app_admin:
                return replace(auth, is_app_admin=True)
            return auth

        monkeypatch.setattr(
            principals.PrincipalService, "for_deferred_member", deferred_with_bypass
        )
        monkeypatch.setattr(
            principals.PrincipalService, "for_workflow_dispatch", workflow_force_admin
        )
        return

    if name == "restore_deferred_key_deployment_admin":
        from app.services import api_key
        from app.services.authz import principals

        original_caller = api_key.ApiKeyService._caller
        original_workflow = principals.PrincipalService.for_workflow_dispatch

        async def live_bypass_on_rebuild(self, key, now, *, started_earlier=False):
            # Pre-F-108: started_earlier only relaxed expiry, not the bypass.
            return await original_caller(self, key, now, started_earlier=False)

        async def keep_key_bypass(self, run):
            auth = await original_workflow(self, run)
            if run.execution_api_key_id is None:
                return auth
            # Undo the dispatch-time strip so the key's deployment-admin flag sticks.
            key_ctx = await api_key.ApiKeyService(self.db).context_for_key(
                run.execution_api_key_id, organization_id=run.organization_id
            )
            return replace(auth, is_app_admin=key_ctx.is_app_admin)

        monkeypatch.setattr(api_key.ApiKeyService, "_caller", live_bypass_on_rebuild)
        monkeypatch.setattr(
            principals.PrincipalService, "for_workflow_dispatch", keep_key_bypass
        )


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
            "authz_m4_mutation_sweep",
            f"--junitxml={report}",
            *NODES,
        ]
        if mutation:
            args.extend(["--m4-mutation", mutation])
        run = subprocess.run(args, cwd=BACKEND, env=env, check=False)
        if run.returncode not in (0, 1) or not report.exists():
            raise SystemExit(f"{mutation or 'baseline'}: pytest failed to run")
        cases = {}
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            name = case.attrib["name"]
            if (
                name in cases
                or case.find("error") is not None
                or case.find("skipped") is not None
            ):
                raise SystemExit(
                    f"{mutation or 'baseline'}: duplicate, error or skip: {name}"
                )
            cases[name] = case.find("failure") is not None
        if run.returncode != int(any(cases.values())):
            raise SystemExit(
                f"{mutation or 'baseline'}: pytest exit disagrees with report"
            )
        return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = from_root(parser.parse_args().out)
    if out.exists():
        parser.error(f"{out} already exists; choose a fresh report path")
    baseline = measure(None)
    required = set.union(*CATCHES.values()) | {
        "test_agents_matrix[M-AGT-042]",
        "test_runs_matrix[M-RUN-108]",
        "test_channels_widgets_matrix[M-CHN-035]",
    }
    if not required <= baseline.keys() or any(baseline.values()):
        raise SystemExit("baseline missing required cases or not green")
    results = []
    for mutation, required_failures in CATCHES.items():
        cases = measure(mutation)
        if cases.keys() != baseline.keys():
            raise SystemExit(f"{mutation}: collected tests differ from baseline")
        failed = sorted(name for name, failure in cases.items() if failure)
        outcome = (
            "caught" if required_failures <= set(failed) else "missing_expected_catch"
        )
        results.append({"name": mutation, "outcome": outcome, "failed": failed})
    record = {
        "suite": "m4-live-vs-deferred",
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
