#!/usr/bin/env python3
"""M3 knowledge-base policy mutation sweep. Faults exist only inside one pytest process."""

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

MATRIX = "tests/integration/test_authz_matrix_knowledge_bases.py::test_knowledge_bases_matrix"
NODES = [
    f"{MATRIX}[M-KB-011]",  # personal read after leave — control
    f"{MATRIX}[M-KB-012]",  # personal write needs home-org membership
    f"{MATRIX}[M-KB-009]",  # read-only key cannot rename personal base
    f"{MATRIX}[M-KB-024]",  # viewer + edit grant can write private org base
    f"{MATRIX}[M-KB-037]",  # non-admin cannot write app-scoped base
    f"{MATRIX}[M-KB-039]",  # app admin can — control for app write
]
CATCHES = {
    "drop_personal_owner_forbid": {"test_knowledge_bases_matrix[M-KB-012]"},
    "ignore_key_ceiling": {"test_knowledge_bases_matrix[M-KB-009]"},
    "skip_grant": {"test_knowledge_bases_matrix[M-KB-024]"},
    "widen_app_scoped_write": {"test_knowledge_bases_matrix[M-KB-037]"},
}


def pytest_addoption(parser):
    parser.addoption("--kb-mutation", choices=list(CATCHES))


@pytest.fixture(autouse=True)
def kb_mutation(request, monkeypatch):
    name = request.config.getoption("--kb-mutation")
    if name is None:
        return
    from app.core.permissions import Perm
    from app.db.models.knowledge_base import KBScope
    from app.services import collection_policy
    from app.services.access import _scope_allows

    original = collection_policy.allows_kb

    async def broken(db, ctx, kb, *, edit):
        if (
            name == "drop_personal_owner_forbid"
            and kb.scope == KBScope.PERSONAL.value
            and edit
        ):
            return collection_policy.owns(ctx, kb) and ctx.key_allows(
                Perm.COLLECTIONS_EDIT
            )
        if name == "ignore_key_ceiling":
            return await original(db, replace(ctx, key_scopes=None), kb, edit=edit)
        if name == "skip_grant" and kb.scope == KBScope.ORG.value:
            # Role scope only — ignore explicit grants that would lift a viewer.
            if kb.organization_id != ctx.organization_id or ctx.user_id is None:
                return False
            return _scope_allows(
                ctx.scope_for(Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW),
                kb,
                ctx.user_id,
            )
        if name == "widen_app_scoped_write" and kb.scope == KBScope.APP.value and edit:
            return True
        return await original(db, ctx, kb, edit=edit)

    monkeypatch.setattr(collection_policy, "allows_kb", broken)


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
            "authz_kb_mutation_sweep",
            f"--junitxml={report}",
            *NODES,
        ]
        if mutation:
            args.extend(["--kb-mutation", mutation])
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
        "test_knowledge_bases_matrix[M-KB-011]",
        "test_knowledge_bases_matrix[M-KB-039]",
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
        "suite": "m3-knowledge-base-policy",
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
