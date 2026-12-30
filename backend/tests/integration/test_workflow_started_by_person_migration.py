"""The 0523 revision on rows that were there before it: which steps' runs a person started.

It owns a database of its own, created here and dropped when the module is done: the
integration database is built from the models and already has the column.
"""

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text

from app.core.config import settings

pytestmark = pytest.mark.anyio

MIGRATION_DATABASE = f"agenticos_started_by_mig_test_p{os.getpid()}"
_MAINTENANCE_DATABASE = "postgres"
_BASE_REVISION = "0522_model_member_assertion"
_TARGET_REVISION = "0523_workflow_started_by_person"

# `triggered_by`, `public_origin`, and the marker the step's run should get.
STARTED = {
    "by hand": ("api", False, True),
    "with an API key": ("api", True, True),
    "over the socket": ("websocket", False, True),
    "in a chat": ("chat", False, True),
    "on a member's page": ("app", False, True),
    "on a public page": ("app", True, False),
    "on a schedule": ("schedule", False, False),
    "by a webhook": ("webhook", True, False),
    "by another workflow": ("workflow_call", False, False),
    "by an agent": ("agent", False, False),
    "by a table": ("table_created", False, False),
}


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _alembic(*args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        capture_output=True,
        text=True,
        cwd=".",
        env={**os.environ, "POSTGRES_DB": MIGRATION_DATABASE},
        timeout=300,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr}"


def _outside_a_transaction(url: str, statement: str) -> None:
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(statement)
    finally:
        engine.dispose()


def _server_reachable(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect():
            return True
    except Exception:
        return False
    finally:
        engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def migration_database() -> Iterator[None]:
    maintenance = _url(_MAINTENANCE_DATABASE)
    if not _server_reachable(maintenance):
        if os.getenv("CI"):
            raise RuntimeError(
                f"No database reachable at {maintenance} but CI is set - refusing to skip."
            )
        pytest.skip("No database reachable - start one with `make docker-db`")

    drop = f'DROP DATABASE IF EXISTS "{MIGRATION_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{MIGRATION_DATABASE}"')
    try:
        yield
    finally:
        _outside_a_transaction(maintenance, drop)


# A delegated run, by the run it was delegated from.
DELEGATED = {
    "delegated by hand": "by hand",
    "delegated on a schedule": "on a schedule",
    "delegated, history gone": "history gone",
    "delegated in a chat of its own": "not a workflow's",
}


def _seed_runs_at_base() -> dict[str, uuid.UUID]:
    """A step's run per entry of `STARTED`, one whose workflow history is gone, a chat's,
    and what some of them delegated."""
    ids = {name: uuid.uuid4() for name in ("user", "org", "agent", "workflow")}
    runs = {name: uuid.uuid4() for name in (*STARTED, "history gone", "not a workflow's")}
    runs |= {name: uuid.uuid4() for name in DELEGATED}
    engine = create_engine(_url(MIGRATION_DATABASE), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:

            def insert(statement: str, **values: object) -> None:
                conn.execute(text(statement), {**ids, **values})

            insert(
                "INSERT INTO users (id, email, is_active, is_app_admin) "
                "VALUES (:user, 'owner@example.com', true, false)"
            )
            insert(
                "INSERT INTO organizations (id, name, slug, created_by_user_id, is_personal) "
                "VALUES (:org, 'Acme', 'acme', :user, false)"
            )
            insert(
                "INSERT INTO agents (id, organization_id, visibility, slug, name, status) "
                "VALUES (:agent, :org, 'private', 'helper', 'Helper', 'published')"
            )
            insert(
                "INSERT INTO workflows (id, organization_id, owner_user_id, visibility, slug, "
                "name, status, draft_revision) "
                "VALUES (:workflow, :org, :user, 'private', 'wf', 'Workflow', 'draft', 0)"
            )
            for name, run_id in runs.items():
                parent = DELEGATED.get(name)
                insert(
                    "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
                    "input_tokens, output_tokens, cost_usd, cost_is_partial, parent_run_id) "
                    "VALUES (:run, :org, :agent, :surface, 'completed', 0, 0, 0, false, :parent)",
                    run=run_id,
                    surface="web" if "not a workflow's" in (name, parent) else "workflow",
                    parent=None if parent is None else runs[parent],
                )
            for name, (triggered_by, public, _expected) in STARTED.items():
                step = {"workflow_run": uuid.uuid4(), "node_run": uuid.uuid4()}
                insert(
                    "INSERT INTO workflow_runs (id, organization_id, workflow_id, "
                    "draft_graph_snapshot, mode, status, triggered_by, public_origin, spent_cost, "
                    "cost_is_partial, next_event_seq, root_run_id, visited_trigger_ids, depth) "
                    "VALUES (:workflow_run, :org, :workflow, '{}'::jsonb, 'test', 'succeeded', "
                    ":triggered_by, :public, 0, false, 0, :workflow_run, '[]'::jsonb, 0)",
                    triggered_by=triggered_by,
                    public=public,
                    **step,
                )
                insert(
                    "INSERT INTO node_runs (id, organization_id, workflow_run_id, "
                    "node_instance_id, scope_path, status) "
                    "VALUES (:node_run, :org, :workflow_run, :instance, '[]'::jsonb, 'succeeded')",
                    instance=uuid.uuid4(),
                    **step,
                )
                # Two attempts on one run: a step that waited for an answer and went on.
                for attempt_no in (1, 2):
                    insert(
                        "INSERT INTO node_attempts (id, organization_id, node_run_id, attempt_no, "
                        "idempotency_key, status, cost, cost_is_partial, started_at, agent_run_id) "
                        "VALUES (:attempt, :org, :node_run, :attempt_no, :key, 'completed', 0, "
                        "false, now(), :run)",
                        attempt=uuid.uuid4(),
                        attempt_no=attempt_no,
                        key=uuid.uuid4().hex,
                        run=runs[name],
                        node_run=step["node_run"],
                    )
    finally:
        engine.dispose()
    return runs


def _columns() -> set[str]:
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'agent_runs'"
                )
            ).all()
    finally:
        engine.dispose()
    return {row[0] for row in rows}


def test_0518_marks_the_steps_of_workflows_a_person_started() -> None:
    _alembic("upgrade", _BASE_REVISION)
    runs = _seed_runs_at_base()
    assert "workflow_started_by_person" not in _columns()

    _alembic("upgrade", _TARGET_REVISION)

    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            stored = dict(
                conn.execute(text("SELECT id, workflow_started_by_person FROM agent_runs"))
                .tuples()
                .all()
            )
    finally:
        engine.dispose()
    assert {name: stored[run_id] for name, run_id in runs.items()} == {
        **{name: expected for name, (_trigger, _public, expected) in STARTED.items()},
        "history gone": None,
        "not a workflow's": None,
        "delegated by hand": True,
        "delegated on a schedule": False,
        "delegated, history gone": None,
        "delegated in a chat of its own": None,
    }


def test_0518_downgrade_drops_the_column() -> None:
    _alembic("upgrade", _TARGET_REVISION)
    assert "workflow_started_by_person" in _columns()

    _alembic("downgrade", _BASE_REVISION)

    assert "workflow_started_by_person" not in _columns()
