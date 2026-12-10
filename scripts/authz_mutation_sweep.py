#!/usr/bin/env python3
"""Mutation sweep for the authorization matrices: break one principal rule at a time.

The M0 matrices (`docs/plans/authz/m0/matrices/`) are only a safety net for moving
the principal constructors if each constructor's behaviour is pinned by some case.
This script checks that: it applies one mutation at a time to the source, runs every
matrix test file, and records which cases failed. A mutation no case catches is
behaviour the matrices do not pin.

Each mutation has a name and one location per stage: `before` is the code as M0
pinned it, `after` the same rule once M1 has moved it into `services/authz/`. A run
for each stage, compared with `compare`, shows whether the moved code is pinned
exactly as well as before: every mutation caught by the same cases.

What makes a result trustworthy, and what the script checks for it:

- the unmutated suite passes first, so no failure is mistaken for a catch;
- each mutation's original text occurs exactly once, so it changes the intended code;
- a collection or import error is reported as `broken`, never as `caught`: a
  mutation that stops the module importing fails every test without testing anything;
- a mutated run must run as many tests as the baseline;
- the source is restored after each mutation and checked against git, also when the
  run is stopped with SIGTERM, SIGHUP or Ctrl-C; a run refuses to start on
  uncommitted changes to the mutated files, which is what catches a SIGKILL that
  left a mutation behind.

Usage (from the repository root; the database is the throwaway test container
`make docker-test-db` starts, unless `POSTGRES_*` name another)::

    uv run --directory backend python ../scripts/authz_mutation_sweep.py check --stage before
    uv run --directory backend python ../scripts/authz_mutation_sweep.py run --stage before \\
        --out docs/plans/authz/m0/mutation_sweep/before-m1.json
    uv run --directory backend python ../scripts/authz_mutation_sweep.py compare A.json B.json

`check` exits 1 if any location does not match exactly once. `run` exits 1 if the
baseline fails or a mutation is `broken` or unanchored. `compare` exits 1 if any
mutation's outcome or catching cases differ between the two runs.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from defusedxml import ElementTree

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
MATRIX_TESTS = "tests/integration/test_authz_matrix_*.py"
CASE_ID = re.compile(r"\[(M-[A-Z]+-\d{3})\]")
PYTEST_ARGS = ["-q", "--no-cov", "-n", "auto", "--maxprocesses", "4", "-p", "no:randomly"]
# The throwaway test database `make docker-test-db` starts (Makefile, TEST_DB_ENV).
TEST_DB_DEFAULTS = {
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5433",
    "POSTGRES_USER": "postgres",
    "POSTGRES_PASSWORD": "postgres",
}

ACCESS = "app/services/access.py"
API_KEY = "app/services/api_key.py"
TRIGGER = "app/services/agent_trigger.py"
DISPATCHER = "app/services/workflow_execution/dispatcher.py"
PRINCIPALS = "app/services/authz/principals.py"


@dataclass(frozen=True)
class Site:
    """One textual edit: `old` must occur exactly once in `file` (relative to `backend/`)."""

    file: str
    old: str
    new: str


@dataclass(frozen=True)
class Mutation:
    """A named break of one rule, located once per stage."""

    name: str
    before: Site
    after: Site | None = None

    def site(self, stage: str) -> Site | None:
        return self.before if stage == "before" else self.after


MEMBER_READ = "    member = await member_repo.get_active(db, organization_id=organization_id, user_id=user_id)\n"
CALLER_ADMIN = "is_app_admin=bool(issuer.is_app_admin and deployment_admin_granted)"
DISPATCH_READ = "    member = await member_repo.get_active(db, organization_id=run.organization_id, user_id=user_id)\n"
MOVED_MEMBER_READ = (
    "        member = await member_repo.get_active(\n"
    "            self.db, organization_id=organization_id, user_id=user_id\n        )\n"
)
MOVED_DISPATCH_READ = (
    "        member = await member_repo.get_active(\n"
    "            self.db, organization_id=run.organization_id, user_id=user_id\n        )\n"
)
MOVED_KEY_ADMIN = "app_admin=bool(issuer.is_app_admin and deployment_admin_granted)"
MOVED_KEY_SCOPES = "key_scopes=frozenset(Perm(scope) for scope in key.scopes if scope in Perm),"
CONTEXT_FOR_KEY = (
    "        return (await self._caller(key, datetime.now(UTC), started_earlier=True)).context\n"
)

MUTATIONS = [
    Mutation(
        "member_context.refuse",
        Site(ACCESS, MEMBER_READ, "    return None\n" + MEMBER_READ),
        Site(PRINCIPALS, MOVED_MEMBER_READ, "        return None\n" + MOVED_MEMBER_READ),
    ),
    Mutation(
        "member_context.stale",
        Site(ACCESS, MEMBER_READ, MEMBER_READ.replace("get_active", "get")),
        Site(PRINCIPALS, MOVED_MEMBER_READ, MOVED_MEMBER_READ.replace("get_active", "get")),
    ),
    Mutation(
        "member_context.noadmin",
        Site(
            ACCESS,
            "        role=member.role,\n        is_app_admin=user.is_app_admin,",
            "        role=member.role,\n        is_app_admin=False,",
        ),
        Site(
            PRINCIPALS,
            "            organization_id=organization_id,\n            role=member.role,\n"
            "            app_admin=user.is_app_admin,",
            "            organization_id=organization_id,\n            role=member.role,\n"
            "            app_admin=False,",
        ),
    ),
    Mutation(
        "acting_member.refuse",
        Site(
            ACCESS,
            "    return await member_context(db, organization_id=organization_id, user_id=member_id)\n",
            "    return None\n",
        ),
        Site(
            PRINCIPALS,
            "        return await self.for_member(organization_id=organization_id, user_id=member_id)\n",
            "        return None\n",
        ),
    ),
    Mutation(
        "decider_context.refuse",
        Site(
            ACCESS,
            "    user = await user_repo.get_by_id(db, user_id)\n    if user is None or not user.is_active:\n"
            "        return None\n    membership = await member_repo.get(",
            "    return None\n    user = await user_repo.get_by_id(db, user_id)\n"
            "    if user is None or not user.is_active:\n        return None\n    membership = await member_repo.get(",
        ),
        Site(
            PRINCIPALS,
            "        user = await user_repo.get_by_id(self.db, user_id)\n"
            "        if user is None or not user.is_active:\n            return None\n",
            "        return None\n        user = await user_repo.get_by_id(self.db, user_id)\n"
            "        if user is None or not user.is_active:\n            return None\n",
        ),
    ),
    Mutation(
        "publisher_context.viewer",
        Site(
            ACCESS,
            "        if membership is not None:\n            role = membership.role\n"
            "    return AuthContext(\n        user_id=publisher_user_id,",
            "        if False:\n            role = membership.role\n    return AuthContext(\n        user_id=publisher_user_id,",
        ),
        Site(
            PRINCIPALS,
            "            if membership is not None:\n                role = membership.role\n",
            "            if False:\n                role = membership.role\n",
        ),
    ),
    Mutation(
        "publisher_context.widen",
        Site(
            ACCESS,
            "    role = OrgRoleName.VIEWER.value\n    if publisher_user_id is not None:",
            "    role = OrgRoleName.OWNER.value\n    if publisher_user_id is not None:",
        ),
        Site(
            PRINCIPALS,
            "        role = OrgRoleName.VIEWER.value\n        if publisher_user_id is not None:",
            "        role = OrgRoleName.OWNER.value\n        if publisher_user_id is not None:",
        ),
    ),
    Mutation(
        "agent_context.no_own_use",
        Site(
            ACCESS, "    held = {(AGENT.key, agent_id, GrantLevel.USE.value)}", "    held = set()"
        ),
        Site(
            PRINCIPALS,
            "        held = {(AGENT.key, agent_id, GrantLevel.USE.value)}",
            "        held = set()",
        ),
    ),
    # Survives by design at M0: no caller passes `grants` (plan §6, M1).
    Mutation(
        "agent_context.no_grants",
        Site(ACCESS, "    held.update(\n", "    set().update(\n"),
        Site(PRINCIPALS, "        held.update(\n", "        set().update(\n"),
    ),
    Mutation(
        "job_context.session_refuse",
        Site(
            API_KEY,
            "    if user_id is None or membership is None:\n        return None\n",
            "    return None\n",
        ),
        Site(
            PRINCIPALS,
            "        if user_id is None or membership is None:\n            return None\n",
            "        return None\n",
        ),
    ),
    Mutation(
        "job_context.key_refuse",
        Site(
            API_KEY,
            "        return replace(ctx, subject_is_publisher_fallback=True)\n",
            "        return None\n",
        ),
        Site(
            PRINCIPALS,
            "            return replace(ctx, subject_is_publisher_fallback=True)\n",
            "            return None\n",
        ),
    ),
    Mutation(
        "_creator_context.refuse",
        Site(
            TRIGGER,
            "        if membership is None:\n            return None\n        return AuthContext(\n"
            "            user_id=trigger.created_by_user_id,\n            routine_id=trigger.id,",
            "        return None\n        return AuthContext(\n            user_id=trigger.created_by_user_id,\n"
            "            routine_id=trigger.id,",
        ),
        Site(
            PRINCIPALS,
            "        if membership is None:\n            return None\n",
            "        return None\n",
        ),
    ),
    Mutation(
        "_principal_context.refuse",
        Site(
            DISPATCHER,
            "    user_id = run.execution_principal_user_id\n",
            "    raise PrincipalRevokedError()\n    user_id = run.execution_principal_user_id\n",
        ),
        Site(
            PRINCIPALS,
            "        user_id = run.execution_principal_user_id\n",
            "        raise PrincipalRevokedError()\n        user_id = run.execution_principal_user_id\n",
        ),
    ),
    # Both deactivation checks at once: `get_active` alone repeats `user.is_active`
    # just before it, so breaking either one changes nothing.
    Mutation(
        "_principal_context.deactivated",
        Site(
            DISPATCHER,
            "    if user is None or not user.is_active:\n        raise PrincipalRevokedError()\n"
            + DISPATCH_READ,
            "    if user is None:\n        raise PrincipalRevokedError()\n"
            + DISPATCH_READ.replace("get_active", "get"),
        ),
        Site(
            PRINCIPALS,
            "        if user is None or not user.is_active:\n            raise PrincipalRevokedError()\n"
            + MOVED_DISPATCH_READ,
            "        if user is None:\n            raise PrincipalRevokedError()\n"
            + MOVED_DISPATCH_READ.replace("get_active", "get"),
        ),
    ),
    Mutation(
        "_caller.admin_without_scope",
        Site(API_KEY, CALLER_ADMIN, "is_app_admin=bool(issuer.is_app_admin)"),
        Site(PRINCIPALS, MOVED_KEY_ADMIN, "app_admin=bool(issuer.is_app_admin)"),
    ),
    Mutation(
        "_caller.never_admin",
        Site(API_KEY, CALLER_ADMIN, "is_app_admin=False"),
        Site(PRINCIPALS, MOVED_KEY_ADMIN, "app_admin=False"),
    ),
    Mutation(
        "_caller.no_narrowing",
        Site(API_KEY, MOVED_KEY_SCOPES, "key_scopes=None,"),
        Site(PRINCIPALS, MOVED_KEY_SCOPES, "key_scopes=None,"),
    ),
    # Authentication stays in `ApiKeyService` (plan §5 [A]): the same location twice.
    Mutation(
        "context_for_key.refuse",
        Site(API_KEY, CONTEXT_FOR_KEY, "        raise AuthenticationError(message=_REFUSED)\n"),
        Site(API_KEY, CONTEXT_FOR_KEY, "        raise AuthenticationError(message=_REFUSED)\n"),
    ),
]


@dataclass(frozen=True)
class Outcome:
    """What one pytest run did: tests run, cases failed or errored, collection errors."""

    tests: int
    failed: list[str]
    errored: list[str]
    collection_errors: list[str]


def matrix_files() -> list[str]:
    return sorted(str(path.relative_to(BACKEND)) for path in BACKEND.glob(MATRIX_TESTS))


def run_pytest(files: list[str]) -> Outcome:
    env = {**TEST_DB_DEFAULTS, **os.environ}
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        # Its own process group: pytest and its xdist workers are grandchildren of
        # `uv run`, so stopping only the direct child would leave them running.
        process = subprocess.Popen(
            ["uv", "run", "pytest", *files, *PYTEST_ARGS, f"--junitxml={report}"],
            cwd=BACKEND,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            process.wait()
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        if not report.exists():
            return Outcome(0, [], [], ["pytest wrote no report"])
        root = ElementTree.parse(report).getroot()
    tests, failed, errored, collection = 0, set(), set(), []
    for case in root.iter("testcase"):
        name = case.get("name", "")
        found = CASE_ID.search(name)
        if case.find("error") is not None and found is None:
            collection.append(f"{case.get('classname', '')}::{name}")
            continue
        tests += 1
        if found is None:
            continue
        if case.find("failure") is not None:
            failed.add(found.group(1))
        elif case.find("error") is not None:
            errored.add(found.group(1))
    return Outcome(tests, sorted(failed), sorted(errored), collection)


def check_sites(stage: str) -> list[str]:
    problems = []
    for mutation in MUTATIONS:
        site = mutation.site(stage)
        if site is None:
            problems.append(f"{mutation.name}: no {stage} location")
            continue
        count = (BACKEND / site.file).read_text().count(site.old)
        if count != 1:
            problems.append(f"{mutation.name}: {site.file} matches {count} times")
    return problems


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )


def mutated_files(stage: str) -> list[str]:
    return sorted(
        {f"backend/{site.file}" for m in MUTATIONS if (site := m.site(stage)) is not None}
    )


def clean(files: list[str]) -> bool:
    return git("diff", "--quiet", "HEAD", "--", *files).returncode == 0


def classify(outcome: Outcome, baseline_tests: int) -> str:
    if outcome.collection_errors or outcome.tests != baseline_tests:
        return "broken"
    return "caught" if outcome.failed or outcome.errored else "survived"


def run(stage: str, out: Path, only: list[str], update: bool) -> int:
    if update and not (only and out.exists()):
        print(
            "--update needs an existing results file and the mutations to re-run", file=sys.stderr
        )
        return 1
    problems = check_sites(stage)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    files = mutated_files(stage)
    if not clean(files):
        print(
            f"uncommitted changes in {', '.join(files)}; commit or discard them first",
            file=sys.stderr,
        )
        return 1
    tests = matrix_files()
    print(f"baseline: {len(tests)} matrix files", flush=True)
    baseline = run_pytest(tests)
    if baseline.failed or baseline.errored or baseline.collection_errors or not baseline.tests:
        print(f"baseline is not green: {baseline}", file=sys.stderr)
        return 1
    print(f"baseline: {baseline.tests} passed", flush=True)
    commit = git("rev-parse", "HEAD").stdout.strip()
    results = []
    status = 0
    for mutation in MUTATIONS:
        if only and mutation.name not in only:
            continue
        site = mutation.site(stage)
        assert site is not None  # check_sites refused a missing location above
        path = BACKEND / site.file
        original = path.read_text()
        try:
            path.write_text(original.replace(site.old, site.new))
            outcome = run_pytest(tests)
        finally:
            path.write_text(original)
        if not clean(files):
            print(f"{site.file} was not restored; stopping", file=sys.stderr)
            return 1
        verdict = classify(outcome, baseline.tests)
        if verdict == "broken":
            status = 1
        print(f"{verdict:9} {mutation.name} {outcome.failed + outcome.errored}", flush=True)
        results.append(
            {
                "name": mutation.name,
                "commit": commit,
                "file": site.file,
                "outcome": verdict,
                "tests": outcome.tests,
                "failed": outcome.failed,
                "errored": outcome.errored,
                "collection_errors": outcome.collection_errors,
            }
        )
    if update:
        record = json.loads(out.read_text())
        if record["stage"] != stage or record["baseline_tests"] != baseline.tests:
            print(
                f"{out} is a {record['stage']} run of {record['baseline_tests']} tests; "
                f"this run is {stage} with {baseline.tests}: run the whole sweep instead",
                file=sys.stderr,
            )
            return 1
        rerun = {entry["name"]: entry for entry in results}
        kept = {
            entry["name"]: entry
            for entry in record["mutations"]
            if entry["name"] not in rerun and any(m.name == entry["name"] for m in MUTATIONS)
        }
        merged = kept | rerun
        record["mutations"] = [merged[m.name] for m in MUTATIONS if m.name in merged]
        record["updated"] = datetime.now(UTC).date().isoformat()
    else:
        record = {
            "stage": stage,
            "commit": commit,
            "date": datetime.now(UTC).date().isoformat(),
            "pytest": ["pytest", MATRIX_TESTS, *PYTEST_ARGS],
            "baseline_tests": baseline.tests,
            "mutations": results,
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2) + "\n")
    print(f"wrote {out}")
    return status


def compare(first: Path, second: Path) -> int:
    a = {m["name"]: m for m in json.loads(first.read_text())["mutations"]}
    b = {m["name"]: m for m in json.loads(second.read_text())["mutations"]}
    differences = []
    for name in sorted(a.keys() | b.keys()):
        if name not in a or name not in b:
            differences.append(f"{name}: only in {first.name if name in a else second.name}")
            continue
        left = (a[name]["outcome"], a[name]["failed"] + a[name]["errored"])
        right = (b[name]["outcome"], b[name]["failed"] + b[name]["errored"])
        if left != right:
            differences.append(f"{name}: {left} -> {right}")
    print(
        "\n".join(differences)
        if differences
        else f"{len(a)} mutations, identical outcomes and cases"
    )
    return 1 if differences else 0


def stop(signum: int, _frame: object) -> None:
    """Turn a stop signal into an exception, so the `finally` that restores the source runs."""
    raise SystemExit(128 + signum)


def main() -> int:
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, stop)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check_cmd = commands.add_parser("check", help="verify every location matches exactly once")
    check_cmd.add_argument("--stage", choices=["before", "after"], required=True)
    run_cmd = commands.add_parser("run", help="run the sweep and write the results")
    run_cmd.add_argument("--stage", choices=["before", "after"], required=True)
    run_cmd.add_argument(
        "--out", type=Path, required=True, help="results file, relative to the repository root"
    )
    run_cmd.add_argument(
        "--update",
        action="store_true",
        help="replace only the named mutations' entries in the existing --out file; "
        "entries for mutations no longer in the list are dropped",
    )
    run_cmd.add_argument("only", nargs="*", help="run only these mutations")
    compare_cmd = commands.add_parser("compare", help="diff two results files")
    compare_cmd.add_argument(
        "first", type=Path, help="results file, relative to the repository root"
    )
    compare_cmd.add_argument(
        "second", type=Path, help="results file, relative to the repository root"
    )
    args = parser.parse_args()
    if args.command == "check":
        problems = check_sites(args.stage)
        print("\n".join(problems) if problems else f"{len(MUTATIONS)} locations match exactly once")
        return 1 if problems else 0
    if args.command == "run":
        return run(args.stage, from_root(args.out), args.only, args.update)
    return compare(from_root(args.first), from_root(args.second))


def from_root(path: Path) -> Path:
    """`uv run --directory backend` changes the working directory, so paths are read from the root."""
    return path if path.is_absolute() else REPO_ROOT / path


if __name__ == "__main__":
    sys.exit(main())
