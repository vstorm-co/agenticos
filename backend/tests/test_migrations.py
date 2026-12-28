"""Migration tests - verify Alembic upgrade/downgrade cycle.

These tests ensure that:
1. All migrations can be applied (upgrade head)
2. All migrations can be rolled back (downgrade base)
3. The upgrade/downgrade cycle is idempotent

**They run against a database of their own, and that is not a nicety.**
`downgrade base` drops every table. These tests used to inherit whatever
`POSTGRES_DB` resolved to - which, in a checkout with a populated `.env`, is the
developer's working database. An ordinary `pytest` run emptied it: model tables
gone, `alembic_version` recreated by the upgrade that followed, and nothing in
the output to say so. The name below is the fix, and it is passed explicitly to
each subprocess rather than left to the environment to get right.

**That database is created here, and dropped again when the module is done.** It
used to have to exist already: `alembic current` was run for its side effect of
failing, and a missing database became a module-level skip. Nothing in the
repository ever created it - the docstring saying so named `make test-migrations`,
which cycles the chain against whatever `POSTGRES_DB` says and never touches this
name - so every test here skipped on every CI run this project has ever had, and a
build stayed green over four assertions nobody was making (#234). A skip meaning
"no Postgres on this laptop" and a skip meaning "nobody has ever answered this"
read identically in pytest's output, and only one of them is acceptable on a
runner; `_demand_a_server` below is where they are told apart.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, delete, insert, inspect, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session as DatabaseSession

from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.db.models.session import Session
from app.db.models.user import User
from app.services.session import SessionService, hash_token

# Owned by this module alone, and by this run of it. Not the integration suite's
# database either: that one builds its schema from the models with `create_all`,
# and alembic finds those tables already present and fails on the first `CREATE
# TABLE`. The process id carries the same weight it does in `tests/conftest.py` -
# this module drops the database it names, so a constant name would mean two runs
# on one machine (two worktrees, or a `make test` beside this one) dropping each
# other's mid-upgrade (#189).
MIGRATION_DATABASE = f"agenticos_migrations_test_p{os.getpid()}"

# Where `CREATE DATABASE` and `DROP DATABASE` are issued from, neither of which
# can run from inside the database it names. Every Postgres image this project
# uses ships it.
_MAINTENANCE_DATABASE = "postgres"


# Historical schemas must not receive columns introduced by today's User mapping.
def _historical_conversation(db: DatabaseSession, **values: object) -> SimpleNamespace:
    """A conversation row holding only `values` and the model's Python defaults.

    The ORM writes NULL into every nullable column the model has at head, and a
    column added after the revision under test does not exist yet. Inserting
    through the model's table names those too when they carry a Python default -
    `kind` does since `0502_rooms` - so the insert goes through a table of the
    columns the revision has, with the defaults of those alone.
    """
    from sqlalchemy import column, table

    from app.db.models.conversation import Conversation

    present = {found["name"] for found in inspect(db.connection()).get_columns("conversations")}
    model = [mapped for mapped in Conversation.__table__.columns if mapped.name in present]
    row: dict[str, object] = {
        mapped.name: mapped.default.arg
        for mapped in model
        if mapped.default is not None and mapped.default.is_scalar
    }
    conversation_id = uuid4()
    row.update(values, id=conversation_id)
    historical = table("conversations", *(column(mapped.name, mapped.type) for mapped in model))
    db.execute(insert(historical).values(row))
    return SimpleNamespace(id=conversation_id)


_HISTORICAL_USER_INSERT = text(
    "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
)


# Keep seeds independent of ORM columns introduced after the revision under test.
_HISTORICAL_ORGANIZATION_INSERT = text(
    "INSERT INTO organizations (id, name, slug, created_by_user_id, is_personal) "
    "VALUES (:id, :name, :slug, :owner, false)"
)


def _historical_agent(
    db: Connection | DatabaseSession, organization_id: UUID, **values: object
) -> SimpleNamespace:
    """An agent written naming only `values` and the columns' Python defaults.

    The ORM names every mapped column, so a column added after the revision a
    test stands at would fail its insert; a core insert names only these.
    """
    from app.db.models.agent import Agent

    agent_id = values.pop("id", None) or uuid4()
    db.execute(
        insert(Agent.__table__).values(id=agent_id, organization_id=organization_id, **values)
    )
    return SimpleNamespace(id=agent_id)


def _url(database: str) -> str:
    """The DSN alembic builds, pointed at a different database on that server.

    Derived from `settings` rather than from `os.environ` so this module and the
    subprocesses it starts cannot disagree about the host, the user or the
    password: `alembic/env.py` builds its URL from the same place, and a laptop
    keeps those three in `backend/.env` rather than in the environment.
    """
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _env() -> dict[str, str]:
    """The environment each alembic subprocess runs in.

    `POSTGRES_DB` is forced rather than defaulted: a default is something an
    outer environment can override, and what it would override is the guard
    that keeps `downgrade base` away from a real database.
    """
    return {**os.environ, "POSTGRES_DB": MIGRATION_DATABASE}


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=_env(),
        timeout=120,
    )


def _why_the_server_did_not_answer(url: str) -> str | None:
    """`None` when the server answers, otherwise the reason it did not.

    The reason is carried out rather than flattened to a bool because a server
    that is up and refusing - a wrong password, a database still in recovery -
    is a third case, and reporting it as the two below sends the reader to the
    wrong place. Telling those apart is the whole job of `_demand_a_server`.
    """
    engine = create_engine(url)
    try:
        with engine.connect():
            return None
    except Exception as exc:  # Any failure to connect is the answer, whatever it was.
        return str(exc).strip()
    finally:
        engine.dispose()


def _outside_a_transaction(url: str, statement: str) -> None:
    """Run one statement with no transaction around it.

    `CREATE DATABASE` and `DROP DATABASE` are refused inside one, and SQLAlchemy
    opens a transaction for anything else.
    """
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(statement)
    finally:
        engine.dispose()


def _demand_a_server(url: str) -> None:
    """Skip where no database can answer, and refuse to skip where one must.

    On a laptop without Docker, skipping is the whole point: `make test` still
    runs everything else. In CI the Postgres service container is declared, so an
    unreachable server means it failed to start - and a skip is then a green build
    over a migration chain nobody applied, which is exactly the failure this
    module was already reporting silently.
    """
    reason = _why_the_server_did_not_answer(url)
    if reason is None:
        return
    if os.getenv("CI"):
        raise RuntimeError(
            f"No database reachable at {url} but CI is set, so the Postgres "
            f"service container did not come up or is refusing us: {reason}. "
            "Refusing to skip the migration suite and report a green build."
        )
    pytest.skip(f"No database reachable ({reason}) - start one with `make docker-db`")


@pytest.fixture(scope="module", autouse=True)
def migration_database() -> Iterator[None]:
    """The database these tests run against, for as long as they need it.

    Creating one is a privileged act, and this module used to refuse to perform
    one on that ground. The refusal cost more than it bought: nothing else created
    the database either, so the suite skipped everywhere rather than running
    somewhere. `CREATE DATABASE` needs no privilege the migrations do not already
    have, `tests/integration/conftest.py` owns its database's lifecycle the same
    way, and the name is a literal with this process's id on it - not something an
    environment variable can steer at a real database, which is what the guard in
    that conftest exists to catch.

    The drop before the create reclaims a leftover from a run that was killed
    outright. That is the only way one survives, since the teardown below runs
    even when the suite fails.
    """
    maintenance = _url(_MAINTENANCE_DATABASE)
    _demand_a_server(maintenance)

    drop = f'DROP DATABASE IF EXISTS "{MIGRATION_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{MIGRATION_DATABASE}"')
    try:
        yield
    finally:
        # FORCE because a connection outliving its subprocess would otherwise
        # leave the database behind. Nobody else ever connects to it.
        _outside_a_transaction(maintenance, drop)


def test_coding_task_revert_columns_round_trip_without_changing_existing_diffs() -> None:
    """0322_coding_task_revert.py and 0323_coding_revert_admission.py preserve legacy diffs."""

    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0321_resource_icons")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    fields = (
        "revert_patch",
        "workspace_ref",
        "reverted_at",
        "snapshot_isolated",
        "revert_job_id",
        "revert_started_at",
        "revert_failure",
    )
    change_id = uuid4()
    files = [{"path": "old.py", "status": "modified", "patch": "-before\n+after\n"}]
    try:
        with DatabaseSession(engine) as db:
            owner_id = uuid4()
            db.execute(
                _HISTORICAL_USER_INSERT,
                {"id": owner_id, "email": f"{owner_id}@example.com"},
            )
            organization_id = uuid4()
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": organization_id,
                    "name": "Legacy diff",
                    "slug": f"legacy-{uuid4()}",
                    "owner": owner_id,
                },
            )
            conversation = _historical_conversation(
                db, organization_id=organization_id, user_id=owner_id, title="Old task"
            )
            db.execute(
                text(
                    "INSERT INTO coding_task_changes (id, organization_id, conversation_id, harness, files, omitted, truncated) "
                    "VALUES (:id, :organization, :conversation, 'codex', CAST(:files AS jsonb), 0, false)"
                ),
                {
                    "id": change_id,
                    "organization": organization_id,
                    "conversation": conversation.id,
                    "files": json.dumps(files),
                },
            )
            db.commit()
        with engine.connect() as db:
            before = set(
                db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = 'coding_task_changes'"
                    )
                ).scalars()
            )
        assert not set(fields) & before
        for action, target in (
            ("upgrade", "head"),
            ("downgrade", "0321_resource_icons"),
            ("upgrade", "head"),
        ):
            result = _alembic(action, target)
            assert result.returncode == 0, result.stderr
            if action == "upgrade":
                with engine.connect() as db:
                    row = db.execute(
                        text(
                            "SELECT files, revert_patch, workspace_ref, reverted_at, snapshot_isolated, revert_job_id, revert_started_at, revert_failure FROM coding_task_changes WHERE id = :id"
                        ),
                        {"id": change_id},
                    ).one()
                assert row == (files, None, None, None, False, None, None, None)
        with engine.connect() as db:
            after = set(
                db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = 'coding_task_changes'"
                    )
                ).scalars()
            )
        assert after - before == set(fields)
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_delete_crosslink_migration_preserves_rows_and_defers_only_checks() -> None:
    """Both cascade orders work on migrated data; dangling references still fail."""
    from app.db.models.agent import Agent, AgentVersion
    from app.db.models.agent_environment import AgentEnvironment
    from app.db.models.agent_trigger import AgentTrigger
    from app.db.models.artifact import Artifact

    for action, revision in (
        ("upgrade", "head"),
        ("downgrade", "0304_merge_evals_platform"),
    ):
        result = _alembic(action, revision)
        assert result.returncode == 0, result.stderr

    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            creator_id, owner_id = uuid4(), uuid4()
            db.execute(
                _HISTORICAL_USER_INSERT,
                [
                    {"id": identity, "email": f"{identity}@example.com"}
                    for identity in (creator_id, owner_id)
                ],
            )
            # This is the 0304 schema, before columns added by later migrations.
            org_id = uuid4()
            db.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
                    "VALUES (:id, 'Crosslinks', :slug, false, :creator)"
                ),
                {"id": org_id, "slug": f"crosslinks-{org_id}", "creator": creator_id},
            )
            agent = _historical_agent(db, org_id, name="Reporter", slug=f"reporter-{uuid4()}")
            chat = _historical_conversation(
                db, organization_id=org_id, user_id=owner_id, title="Private"
            )
            db.flush()
            version = AgentVersion(organization_id=org_id, agent_id=agent.id, version=1, spec={})
            db.add(version)
            db.flush()
            environment = AgentEnvironment(
                organization_id=org_id, agent_id=agent.id, version_id=version.id, name="staging"
            )
            db.add(environment)
            db.flush()
            page = Artifact(
                organization_id=org_id,
                agent_id=agent.id,
                environment_id=environment.id,
                name="report",
                title="Report",
            )
            routine_id = uuid4()
            db.add(page)
            db.execute(
                text(
                    "INSERT INTO agent_triggers "
                    "(id, organization_id, agent_id, created_by_user_id, prompt, "
                    "interval_seconds, next_fire_at, answer_to, delivery_conversation_id, "
                    "is_active, trigger_type, schedule_kind, event_config) "
                    "VALUES (:id, :organization, :agent, :creator, 'Report', "
                    "300, :next_fire, 'conversation', :chat, true, 'schedule', 'interval', '{}')"
                ),
                {
                    "id": routine_id,
                    "organization": org_id,
                    "agent": agent.id,
                    "creator": owner_id,
                    "next_fire": datetime.now(UTC),
                    "chat": chat.id,
                },
            )
            db.commit()
            agent_id = agent.id
            page_id = page.id
            environment_id, chat_id = environment.id, chat.id

        constraints = (
            "agent_triggers_delivery_conversation_id_fkey",
            "artifacts_environment_id_fkey",
        )
        # Per parent table: its SET NULL key, then its cascade, each (table, name, column).
        cascades = (
            (
                "users",
                (
                    (
                        "agent_triggers",
                        "agent_triggers_created_by_user_id_fkey",
                        "created_by_user_id",
                    ),
                    ("conversations", "conversations_user_id_fkey", "user_id"),
                ),
                delete(User).where(User.id == owner_id),
                constraints[0],
            ),
            (
                "agents",
                (
                    ("artifacts", "artifacts_agent_id_fkey", "agent_id"),
                    ("agent_environments", "agent_environments_agent_id_fkey", "agent_id"),
                ),
                delete(Agent).where(Agent.id == agent_id),
                constraints[1],
            ),
        )

        def cascade_last(
            db: DatabaseSession, parent: str, keys: tuple[tuple[str, str, str], ...]
        ) -> None:
            """Re-create the SET NULL key, then the cascade, so the cascade fires last.

            A table's triggers fire in name order, and an RI trigger is named after its
            OID, so the comparison is textual: once the cluster's OID counter gains a
            digit, a newly created trigger sorts before every older one. Re-creating
            both keys gives them neighbouring OIDs, whatever the counter has reached.
            """
            for (table, name, column), action in zip(keys, ("SET NULL", "CASCADE"), strict=True):
                db.execute(
                    text(
                        f"ALTER TABLE {table} DROP CONSTRAINT {name}, ADD CONSTRAINT {name} "
                        f"FOREIGN KEY ({column}) REFERENCES {parent}(id) ON DELETE {action}"
                    )
                )
            fired = db.scalars(
                text(
                    "SELECT c.confdeltype FROM pg_trigger t "
                    "JOIN pg_constraint c ON c.oid = t.tgconstraint "
                    "WHERE t.tgrelid = CAST(:parent AS regclass) "
                    "AND c.conname IN (:set_null, :cascade) ORDER BY t.tgname"
                ),
                {"parent": parent, "set_null": keys[0][1], "cascade": keys[1][1]},
            ).all()
            assert fired == ["n", "n", "c", "c"]

        # Prove the old, migrated schema has the same defect as create_all.
        for parent, keys, deletion, constraint in cascades:
            with DatabaseSession(engine) as db:
                cascade_last(db, parent, keys)
                # Unchanged FK columns are rechecked when this transaction has
                # already written the surviving row, as in the integration tests.
                db.execute(
                    update(AgentTrigger)
                    .where(AgentTrigger.id == routine_id)
                    .values(prompt="Updated report")
                )
                db.execute(
                    update(Artifact).where(Artifact.id == page_id).values(title="Updated report")
                )
                with pytest.raises(IntegrityError, match=constraint):
                    db.execute(deletion)

        for action, revision, deferred in (
            ("upgrade", "head", True),
            ("downgrade", "0304_merge_evals_platform", False),
            ("upgrade", "head", True),
        ):
            result = _alembic(action, revision)
            assert result.returncode == 0, result.stderr
            with engine.connect() as connection:
                rows = connection.execute(
                    text(
                        "SELECT conname, condeferrable, condeferred, confdeltype FROM pg_constraint WHERE conname IN (:routine, :page)"
                    ),
                    {"routine": constraints[0], "page": constraints[1]},
                ).all()
                assert len(rows) == 2
                assert all(
                    row.condeferrable == deferred
                    and row.condeferred == deferred
                    and row.confdeltype == "n"
                    for row in rows
                )

        for reordered in (False, True):
            with DatabaseSession(engine) as db:
                assert (
                    db.scalar(select(Artifact.environment_id).where(Artifact.id == page_id))
                    == environment_id
                )
                assert (
                    db.scalar(
                        select(AgentTrigger.delivery_conversation_id).where(
                            AgentTrigger.id == routine_id
                        )
                    )
                    == chat_id
                )
                if reordered:
                    for parent, keys, _, _ in cascades:
                        cascade_last(db, parent, keys)
                db.execute(
                    update(AgentTrigger)
                    .where(AgentTrigger.id == routine_id)
                    .values(prompt="Updated report")
                )
                db.execute(
                    update(Artifact).where(Artifact.id == page_id).values(title="Updated report")
                )
                db.execute(delete(User).where(User.id == owner_id))
                db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
                assert (
                    db.scalar(
                        select(AgentTrigger.delivery_conversation_id).where(
                            AgentTrigger.id == routine_id
                        )
                    )
                    is None
                )
                db.execute(text("SET CONSTRAINTS ALL DEFERRED"))
                db.execute(delete(Agent).where(Agent.id == agent_id))
                db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
                surviving_page = db.get(Artifact, page_id)
                assert surviving_page is not None
                assert surviving_page.agent_id is None
                assert surviving_page.environment_id is None
                # Roll back rows and reordered constraints before the next case.

        for statement, constraint in (
            (
                update(AgentTrigger)
                .where(AgentTrigger.id == routine_id)
                .values(delivery_conversation_id=uuid4()),
                constraints[0],
            ),
            (
                update(Artifact).where(Artifact.id == page_id).values(environment_id=uuid4()),
                constraints[1],
            ),
        ):
            with DatabaseSession(engine) as db:
                db.execute(statement)
                with pytest.raises(IntegrityError, match=constraint):
                    db.commit()
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
    finally:
        engine.dispose()


def test_run_conversation_check_waits_for_every_account_delete_cascade() -> None:
    """Deleting an account succeeds in either trigger order once its runs were written."""
    from app.db.models.agent_run import AgentRun

    constraint = "agent_runs_conversation_id_fkey"
    for action, revision in (
        ("upgrade", "head"),
        ("downgrade", "0331_routine_overlap_attempt"),
    ):
        result = _alembic(action, revision)
        assert result.returncode == 0, result.stderr

    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            creator_id, owner_id = uuid4(), uuid4()
            db.execute(
                _HISTORICAL_USER_INSERT,
                [
                    {"id": identity, "email": f"{identity}@example.com"}
                    for identity in (creator_id, owner_id)
                ],
            )
            org_id = uuid4()
            db.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
                    "VALUES (:id, 'Erasure', :slug, false, :creator)"
                ),
                {"id": org_id, "slug": f"erasure-{org_id}", "creator": creator_id},
            )
            agent = _historical_agent(db, org_id, name="Helper", slug=f"helper-{uuid4()}")
            chat = _historical_conversation(
                db, organization_id=org_id, user_id=owner_id, title="Private"
            )
            db.flush()
            # Core inserts still apply current Python defaults to later columns;
            # historical SQL must stay independent of the model at head.
            run_id = uuid4()
            db.execute(
                text(
                    "INSERT INTO agent_runs "
                    "(id, organization_id, agent_id, user_id, conversation_id, started_at, "
                    "surface, status, input_tokens, output_tokens, cost_usd, cost_is_partial, "
                    "routine_kind, routine_policy) VALUES "
                    "(:id, :org, :agent, :owner, :chat, :started, 'web', 'running', "
                    "0, 0, 0, false, 'trigger', '{\"approved_sources\": []}'::jsonb)"
                ),
                {
                    "id": run_id,
                    "org": org_id,
                    "agent": agent.id,
                    "owner": owner_id,
                    "chat": chat.id,
                    "started": datetime.now(UTC),
                },
            )
            db.commit()

        # Re-creating a constraint gives its RI triggers a newer OID, so its action
        # fires after the other one. Each statement forces one of the two orders.
        reorders = (
            "ALTER TABLE conversations DROP CONSTRAINT conversations_user_id_fkey, "
            "ADD CONSTRAINT conversations_user_id_fkey FOREIGN KEY (user_id) "
            "REFERENCES users(id) ON DELETE CASCADE",
            "ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_user_id_fkey, "
            "ADD CONSTRAINT agent_runs_user_id_fkey FOREIGN KEY (user_id) "
            "REFERENCES users(id) ON DELETE SET NULL",
        )

        def erase(db: DatabaseSession, reorder: str) -> None:
            db.execute(text(reorder))
            # The erasure clears policy on the person's runs before deleting the
            # account, so PostgreSQL rechecks the run's foreign keys on SET NULL.
            db.execute(update(AgentRun).where(AgentRun.id == run_id).values(routine_policy=None))
            db.execute(delete(User).where(User.id == owner_id))

        failures = 0
        for reorder in reorders:
            with DatabaseSession(engine) as db:
                try:
                    erase(db, reorder)
                except IntegrityError as exc:
                    assert constraint in str(exc)
                    failures += 1
        assert failures == 1, "the old schema must fail in exactly one trigger order"

        for action, revision, deferred in (
            ("upgrade", "head", True),
            ("downgrade", "0331_routine_overlap_attempt", False),
            ("upgrade", "head", True),
        ):
            result = _alembic(action, revision)
            assert result.returncode == 0, result.stderr
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT condeferrable, condeferred, confdeltype FROM pg_constraint "
                        "WHERE conname = :name"
                    ),
                    {"name": constraint},
                ).one()
                assert (row.condeferrable, row.condeferred, row.confdeltype) == (
                    deferred,
                    deferred,
                    "n",
                )

        for reorder in reorders:
            with DatabaseSession(engine) as db:
                erase(db, reorder)
                db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
                survivor = db.get(AgentRun, run_id)
                assert survivor is not None
                assert survivor.user_id is None
                assert survivor.conversation_id is None
                # Roll back so the next order starts from the same rows.

        with DatabaseSession(engine) as db:
            db.execute(
                update(AgentRun).where(AgentRun.id == run_id).values(conversation_id=uuid4())
            )
            with pytest.raises(IntegrityError, match=constraint):
                db.commit()
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
    finally:
        engine.dispose()


class TestMigrations:
    """Test Alembic migration integrity."""

    def test_upgrade_head(self):
        """Test that all migrations can be applied successfully."""
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, f"Migration upgrade failed:\n{result.stderr}"

    def test_downgrade_base(self):
        """Test that all migrations can be rolled back."""
        # First upgrade to head
        up = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            capture_output=True,
            text=True,
            cwd=".",
            env=_env(),
        )
        assert up.returncode == 0, f"Migration upgrade failed:\n{up.stderr}"

        # Then downgrade to base
        down = subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            capture_output=True,
            text=True,
            cwd=".",
            env=_env(),
        )
        assert down.returncode == 0, f"Migration downgrade failed:\n{down.stderr}"

    def test_upgrade_downgrade_cycle(self):
        """Test that upgrade → downgrade → upgrade produces consistent state."""
        for action, target in (("upgrade", "head"), ("downgrade", "base"), ("upgrade", "head")):
            result = _alembic(action, target)
            assert result.returncode == 0, f"alembic {action} {target} failed:\n{result.stderr}"

    def test_current_matches_head(self):
        """Test that current migration revision matches head after upgrade."""
        up = _alembic("upgrade", "head")
        assert up.returncode == 0, f"Migration upgrade failed:\n{up.stderr}"

        result = _alembic("current")
        assert result.returncode == 0
        assert "(head)" in result.stdout, (
            f"Current revision is not at head:\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )


@pytest.mark.parametrize(
    "starting_revision",
    [
        "0248_merge_self_improvement",
        "0250_discord_channel",
        "0252_index_rag_parent_doc_id",
        "0253_helper_snapshots",
        "0254_merge_eval_rag_index",
        "0295_tool_approval_consent",
        "0296_merge_evals_main",
        "0303_merge_workflow_onboarding",
        "0312_skill_check_reasons",
        "0314_tool_approval_always_asks",
        "0306_shared_page_attribution",
        "0345_matrix_channel",
        "0345_merge_mcp_and_personal",
        "0349_personal_work_context",
        "0350_member_onboarding_progress",
        "0375_native_integration_triggers",
        "0330_linear_trigger",
        "0400_embedding_endpoint_price",
        "0401_google_chat_channel",
    ],
)
def test_improvement_merge_upgrades_either_existing_history(starting_revision: str) -> None:
    down = _alembic("downgrade", "base")
    assert down.returncode == 0, down.stderr
    prior = _alembic("upgrade", starting_revision)
    assert prior.returncode == 0, prior.stderr
    user_id = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) "
                    "VALUES (:id, 'merge-upgrade@example.com', true, false)"
                ),
                {"id": user_id},
            )
        upgraded = _alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
                ).scalar_one()
                == "merge-upgrade@example.com"
            )
            assert (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
            )
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
    finally:
        engine.dispose()


@pytest.mark.parametrize("table", ["notifications", "notification_preferences"])
def test_eval_upgrade_preserves_existing_main_notification_rows(table: str) -> None:
    """Intermediate eval checks must accept populated, already deployed main events."""
    down = _alembic("downgrade", "base")
    assert down.returncode == 0, down.stderr
    prior = _alembic("upgrade", "0303_merge_workflow_onboarding")
    assert prior.returncode == 0, prior.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            user_id = uuid4()
            connection.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) "
                    "VALUES (:id, 'notification-upgrade@example.com', true, false)"
                ),
                {"id": user_id},
            )
            definition = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = to_regclass(:table) AND contype = 'c' "
                    "AND pg_get_constraintdef(oid) LIKE '%event_type%'"
                ),
                {"table": table},
            ).scalar_one()
            events = set(re.findall(r"'([^']+)'", definition))
            assert {"capability_requested", "suggestion", "finding"} <= events
            if table == "notifications":
                insert = text(
                    "INSERT INTO notifications "
                    "(id, recipient_user_id, event_type, occurrence_id, summary, in_app_visible) "
                    "VALUES (:id, :user, :event, :event, 'Retain this notification', true)"
                )
            else:
                insert = text(
                    "INSERT INTO notification_preferences "
                    "(id, user_id, event_type, channel, enabled) "
                    "VALUES (:id, :user, :event, 'in_app', false)"
                )
            connection.execute(
                insert,
                [{"id": uuid4(), "user": user_id, "event": event} for event in sorted(events)],
            )
            snapshot = text(
                "SELECT row_to_json(t)::text FROM notifications t ORDER BY id"
                if table == "notifications"
                else "SELECT row_to_json(t)::text FROM notification_preferences t ORDER BY id"
            )
            before = connection.execute(snapshot).scalars().all()
        upgraded = _alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.connect() as connection:
            assert connection.execute(snapshot).scalars().all() == before
        checked = _alembic("check")
        assert checked.returncode == 0, checked.stderr
    finally:
        engine.dispose()


class TestBotTranscriptionSwitch:
    """`0151_bot_transcription_switch.py`: no bot starts transcribing on upgrade.

    A bot with no pair used to be a bot that did not transcribe, and a new bot
    with no pair inherits one. The backfill is what keeps the first from turning
    into the second underneath its operator - the acceptance criterion "a bot
    that had no pair before the migration still does not transcribe" (#1797).
    """

    def test_a_pairless_bot_is_switched_off_and_a_paired_one_keeps_its_pair(self):
        assert _alembic("downgrade", "base").returncode == 0
        up = _alembic("upgrade", "0150_org_speech_settings")
        assert up.returncode == 0, up.stderr

        org = "00000000-0000-0000-0000-0000000000a1"
        bots = {
            "paired": ("00000000-0000-0000-0000-0000000000b1", "openai", "whisper-1"),
            "pairless": ("00000000-0000-0000-0000-0000000000b2", None, None),
            "half": ("00000000-0000-0000-0000-0000000000b3", "openai", None),
        }
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                # Rows written the way 0106's schema allowed, so the creator need
                # not exist: replica mode skips the foreign-key triggers.
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO organizations (id, name, slug, is_personal, "
                        "created_by_user_id) VALUES (:id, 'Acme', 'acme', false, :id)"
                    ),
                    {"id": org},
                )
                for bot_id, provider, model in bots.values():
                    connection.execute(
                        text(
                            "INSERT INTO channel_bots (id, organization_id, platform, name, "
                            "token_encrypted, secret_key_version, is_active, webhook_mode, "
                            "access_policy, speech_to_text_provider, speech_to_text_model) "
                            "VALUES (:id, :org, 'telegram', 'bot', 'x', 1, true, false, '{}', "
                            ":provider, :model)"
                        ),
                        {"id": bot_id, "org": org, "provider": provider, "model": model},
                    )

            up = _alembic("upgrade", "0151_bot_transcription_switch")
            assert up.returncode == 0, up.stderr

            with engine.connect() as connection:
                rows = {
                    str(row[0]): (row[1], row[2], row[3])
                    for row in connection.execute(
                        text(
                            "SELECT id, transcribe_voice_notes, speech_to_text_provider, "
                            "speech_to_text_model FROM channel_bots"
                        )
                    )
                }
        finally:
            engine.dispose()

        assert rows[bots["paired"][0]] == (True, "openai", "whisper-1")
        assert rows[bots["pairless"][0]] == (False, None, None)
        # Half a pair could not transcribe either, and the CHECK now refuses one.
        assert rows[bots["half"][0]] == (False, None, None)

        down = _alembic("downgrade", "0150_org_speech_settings")
        assert down.returncode == 0, down.stderr

    def test_a_paired_bot_is_given_the_key_its_profile_lookup_would_have_found(self):
        """The profile lookup is gone, so 0107 writes down the key it would have
        used - the first keyed profile by label for the bot's provider, with no
        address of its own - but only a key a bot may now be saved with: an
        organization-visible API key for that provider. Anything else leaves
        the key null, which the form shows as "choose a key"."""
        assert _alembic("downgrade", "base").returncode == 0
        up = _alembic("upgrade", "0150_org_speech_settings")
        assert up.returncode == 0, up.stderr

        org, other_org = (
            "00000000-0000-0000-0000-0000000000a1",
            "00000000-0000-0000-0000-0000000000a2",
        )
        owner = "00000000-0000-0000-0000-0000000000c1"
        secrets = {
            # Each is its id, then its organization, purpose, kind and visibility.
            "proxy": ("00000000-0000-0000-0000-0000000000d1", org, "openai", "api_key", "org"),
            "real": ("00000000-0000-0000-0000-0000000000d2", org, "openai", "api_key", "org"),
            "later": ("00000000-0000-0000-0000-0000000000d3", org, "openai", "api_key", "org"),
            "private": ("00000000-0000-0000-0000-0000000000d4", org, "groq", "api_key", "private"),
            "custom": ("00000000-0000-0000-0000-0000000000d5", org, "custom", "api_key", "org"),
        }
        profiles = [
            # Each is a label, a provider, the secret it names and its own address.
            ("a proxy", "openai", "proxy", "http://litellm.local/v1"),
            ("b real", "openai", "real", None),
            ("c later", "openai", "later", None),
            ("d groq", "groq", "private", None),
            ("e mistral", "mistral", "custom", None),
        ]
        bots = {
            "openai": ("00000000-0000-0000-0000-0000000000b1", org, "openai", "whisper-1"),
            "groq": ("00000000-0000-0000-0000-0000000000b2", org, "groq", "whisper-large-v3"),
            "mistral": (
                "00000000-0000-0000-0000-0000000000b3",
                org,
                "mistral",
                "voxtral-mini-latest",
            ),
            "elsewhere": ("00000000-0000-0000-0000-0000000000b4", other_org, "openai", "whisper-1"),
            "pairless": ("00000000-0000-0000-0000-0000000000b5", org, None, None),
        }
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    _HISTORICAL_USER_INSERT,
                    {"id": owner, "email": "paired-bot-owner@example.test"},
                )
                for org_id, slug in ((org, "acme"), (other_org, "other")):
                    connection.execute(
                        text(
                            "INSERT INTO organizations (id, name, slug, is_personal, "
                            "created_by_user_id) VALUES (:id, :slug, :slug, false, :owner)"
                        ),
                        {"id": org_id, "slug": slug, "owner": owner},
                    )
                for name, (secret_id, org_id, purpose, kind, visibility) in secrets.items():
                    connection.execute(
                        text(
                            "INSERT INTO organization_secrets (id, organization_id, name, kind, "
                            "purpose, visibility, owner_user_id, sealed_secret, hint, "
                            "key_version) VALUES (:id, :org, :name, :kind, :purpose, "
                            ":visibility, :owner, 'sealed', 'abcd', 1)"
                        ),
                        {
                            "id": secret_id,
                            "org": org_id,
                            "name": name,
                            "kind": kind,
                            "purpose": purpose,
                            "visibility": visibility,
                            "owner": owner,
                        },
                    )
                for label, provider, secret, base_url in profiles:
                    connection.execute(
                        text(
                            "INSERT INTO model_profiles (id, organization_id, label, provider, "
                            "model, secret_id, base_url) VALUES (gen_random_uuid(), "
                            ":org, :label, :provider, 'x', :secret, :base_url)"
                        ),
                        {
                            "org": org,
                            "label": label,
                            "provider": provider,
                            "secret": secrets[secret][0],
                            "base_url": base_url,
                        },
                    )
                for bot_id, org_id, provider, model in bots.values():
                    connection.execute(
                        text(
                            "INSERT INTO channel_bots (id, organization_id, platform, name, "
                            "token_encrypted, secret_key_version, is_active, webhook_mode, "
                            "access_policy, speech_to_text_provider, speech_to_text_model) "
                            "VALUES (:id, :org, 'telegram', 'bot', 'x', 1, true, false, '{}', "
                            ":provider, :model)"
                        ),
                        {"id": bot_id, "org": org_id, "provider": provider, "model": model},
                    )

            up = _alembic("upgrade", "0151_bot_transcription_switch")
            assert up.returncode == 0, up.stderr

            with engine.connect() as connection:
                keys = {
                    str(row[0]): None if row[1] is None else str(row[1])
                    for row in connection.execute(
                        text("SELECT id, speech_to_text_secret_id FROM channel_bots")
                    )
                }
        finally:
            engine.dispose()

        # The first by label with no address of its own - not the proxy, which
        # sorts first, and not the one after it.
        assert keys[bots["openai"][0]] == secrets["real"][0]
        # A member's private key is never spent for everybody's voice notes.
        assert keys[bots["groq"][0]] is None
        # A key stored for another purpose is not this provider's.
        assert keys[bots["mistral"][0]] is None
        # Another organization's profiles are not this bot's.
        assert keys[bots["elsewhere"][0]] is None
        assert keys[bots["pairless"][0]] is None

        down = _alembic("downgrade", "0150_org_speech_settings")
        assert down.returncode == 0, down.stderr


class TestReviewQueueKey:
    """`0174_case_score_agent_key.py`: a score keeps the agent that answered, and
    at most one score of a case waits for review for each agent."""

    def test_each_agent_keeps_one_waiting_score_of_a_case_and_the_rest_leave(self):
        assert _alembic("downgrade", "base").returncode == 0
        up = _alembic("upgrade", "0178_eval_run_proposal_check")
        assert up.returncode == 0, up.stderr

        org, dataset, case, revision = (
            "00000000-0000-0000-0000-0000000000a1",
            "00000000-0000-0000-0000-0000000000d1",
            "00000000-0000-0000-0000-0000000000c1",
            "00000000-0000-0000-0000-0000000000c2",
        )
        first, second = (
            "00000000-0000-0000-0000-0000000000e1",
            "00000000-0000-0000-0000-0000000000e2",
        )
        runs = {
            "first": ("00000000-0000-0000-0000-0000000000f1", first),
            "second": ("00000000-0000-0000-0000-0000000000f2", second),
        }
        eval_run = "00000000-0000-0000-0000-0000000000b1"
        # (run, eval run, passed, review state, minutes after the first score)
        scores = {
            "older fail": ("first", None, False, "pending", 0),
            "newer fail": ("first", None, False, "pending", 1),
            "judge error": (None, eval_run, None, "pending", 2),
            "decided": ("first", None, True, "done", 3),
            "other agent": ("second", None, None, "pending", 0),
            "no agent": (None, None, False, "pending", 0),
        }
        ids = {name: f"00000000-0000-0000-0000-{n:012d}" for n, name in enumerate(scores, 1)}
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                # Replica mode skips the foreign-key triggers, so the agents,
                # the dataset and its version need not exist.
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                for run_id, agent_id in runs.values():
                    connection.execute(
                        text(
                            "INSERT INTO agent_runs (id, organization_id, agent_id, surface, "
                            "status, input_tokens, output_tokens, cost_usd, cost_is_partial) "
                            "VALUES (:id, :org, :agent, 'api', 'completed', 0, 0, 0, false)"
                        ),
                        {"id": run_id, "org": org, "agent": agent_id},
                    )
                connection.execute(
                    text(
                        "INSERT INTO eval_runs (id, organization_id, agent_id, dataset_id, "
                        "dataset_version_id, status, purpose, paired, from_recordings, "
                        "live_reads, reruns, scoring, scoring_hash, estimate_usd, "
                        "rerun_ceiling_usd, routed_to_review, routed_replacing) VALUES "
                        "(:id, :org, :agent, :dataset, :dataset, 'completed', 'manual', false, "
                        "false, false, 0, '{}', 'x', 0, 0, 0, 0)"
                    ),
                    {"id": eval_run, "org": org, "agent": first, "dataset": dataset},
                )
                for name, (run, evaluated, passed, state, minutes) in scores.items():
                    connection.execute(
                        text(
                            "INSERT INTO case_scores (id, organization_id, dataset_id, "
                            "case_revision_id, case_id, run_id, eval_run_id, scoring, results, "
                            "passed, review_state, created_at) VALUES (:id, :org, :dataset, "
                            ":revision, :case, :run, :eval_run, '{}', '[]', :passed, :state, "
                            "TIMESTAMPTZ '2026-10-01 12:00+00' + make_interval(mins => :minutes))"
                        ),
                        {
                            "id": ids[name],
                            "org": org,
                            "dataset": dataset,
                            "revision": revision,
                            "case": case,
                            "run": None if run is None else runs[run][0],
                            "eval_run": evaluated,
                            "passed": passed,
                            "state": state,
                            "minutes": minutes,
                        },
                    )

            up = _alembic("upgrade", "0174_case_score_agent_key")
            assert up.returncode == 0, up.stderr

            with engine.connect() as connection:
                rows = {
                    str(row[0]): (None if row[1] is None else str(row[1]), row[2])
                    for row in connection.execute(
                        text("SELECT id, agent_id, review_state FROM case_scores")
                    )
                }
        finally:
            engine.dispose()

        assert {name: rows[ids[name]] for name in scores} == {
            "older fail": (first, "none"),
            "newer fail": (first, "pending"),
            "judge error": (first, "none"),
            "decided": (first, "done"),
            "other agent": (second, "pending"),
            "no agent": (None, "pending"),
        }
        assert "2 duplicate scores waiting for review left the queue undecided" in up.stderr

        down = _alembic("downgrade", "0178_eval_run_proposal_check")
        assert down.returncode == 0, down.stderr


@pytest.mark.parametrize("table", ["notifications", "notification_preferences"])
def test_workflow_migrations_preserve_main_notification_types(table: str) -> None:
    """Workflow CHECK rebuilds must retain the event types already deployed on main."""
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as connection:
            definition = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = to_regclass(:table) AND contype = 'c' "
                    "AND pg_get_constraintdef(oid) LIKE '%event_type%'"
                ),
                {"table": table},
            ).scalar_one()
        for event in (
            "capability_requested",
            "suggestion",
            "finding",
            "workflow_notification",
            "artifact_owner_changed",
            "artifact_share_requested",
            "workflow_log_alert",
            "channel_binding_requested",
            "channel_binding_decided",
            "content_reported",
            "workflow_input_requested",
            "table_cells_review",
        ):
            assert f"'{event}'" in definition
    finally:
        engine.dispose()


def test_workflow_child_cost_migration_rolls_up_each_charge_once() -> None:
    """Backfill explicit nested calls, preserving own spend and excluding trigger chains."""
    import uuid
    from datetime import UTC, datetime
    from decimal import Decimal

    from sqlalchemy.orm import Session

    from app.db.models.organization import Organization
    from app.db.models.user import User
    from app.db.models.workflow import Workflow
    from app.db.models.workflow_run import NodeRun, WorkflowRun

    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with Session(engine) as db:
            owner = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
            db.add(owner)
            db.flush()
            org = Organization(
                name="Costs", slug=f"costs-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
            )
            db.add(org)
            db.flush()
            workflow = Workflow(
                organization_id=org.id,
                owner_user_id=owner.id,
                name="Calls",
                slug=f"calls-{uuid.uuid4().hex[:8]}",
                draft_graph={},
            )
            db.add(workflow)
            db.flush()
            runs: list[WorkflowRun] = []
            steps: list[NodeRun] = []
            for amount in range(1, 5):
                run_id = uuid.uuid4()
                run = WorkflowRun(
                    id=run_id,
                    organization_id=org.id,
                    workflow_id=workflow.id,
                    mode="test",
                    draft_graph_snapshot={},
                    status="succeeded",
                    triggered_by="api",
                    execution_principal_user_id=owner.id,
                    root_run_id=run_id,
                    node_count=1,
                    spent_cost=Decimal(amount),
                    cost_is_partial=amount == 3,
                    started_at=datetime.now(UTC),
                )
                db.add(run)
                db.flush()
                step = NodeRun(
                    organization_id=org.id,
                    workflow_run_id=run.id,
                    node_instance_id=uuid.uuid4(),
                    scope_path=[],
                    status="succeeded",
                )
                db.add(step)
                db.flush()
                runs.append(run)
                steps.append(step)
            runs[1].parent_node_run_id = steps[0].id
            runs[2].parent_node_run_id = steps[1].id
            # A trigger can share the root without being a called workflow.
            runs[3].root_run_id = runs[0].id
            ids = [run.id for run in runs]
            db.commit()
        down = _alembic("downgrade", "0225_workflow_api_key_authority")
        assert down.returncode == 0, down.stderr
        again = _alembic("upgrade", "head")
        assert again.returncode == 0, again.stderr
        with engine.connect() as connection:
            rows = [
                connection.execute(
                    text(
                        "SELECT spent_cost, child_cost, cost_is_partial FROM workflow_runs WHERE id = :id"
                    ),
                    {"id": run_id},
                ).one()
                for run_id in ids
            ]
        assert [(row.spent_cost, row.child_cost) for row in rows] == [
            (Decimal(1), Decimal(5)),
            (Decimal(2), Decimal(3)),
            (Decimal(3), Decimal(0)),
            (Decimal(4), Decimal(0)),
        ]
        assert [row.cost_is_partial for row in rows] == [True, True, True, False]
    finally:
        engine.dispose()


class TestLegacyCookieSessionRevocation:
    @pytest.mark.anyio
    @pytest.mark.security
    async def test_upgrade_revokes_old_refresh_chains_without_restoring_them_on_downgrade(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        up = _alembic("upgrade", "0172_mcp_health_queue_clock")
        assert up.returncode == 0, up.stderr
        engine = create_async_engine(
            f"{settings.DATABASE_URL.rsplit('/', 1)[0]}/{MIGRATION_DATABASE}"
        )
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as db:
                user_id, admin_id = uuid4(), uuid4()
                await db.execute(
                    _HISTORICAL_USER_INSERT,
                    [
                        {"id": user_id, "email": f"cookie-migration-{user_id}@example.com"},
                        {"id": admin_id, "email": f"cookie-admin-{admin_id}@example.com"},
                    ],
                )
                now = datetime.now(UTC)
                old_id, impersonation_id, ended_id = uuid4(), uuid4(), uuid4()
                # Seed the historical schema without today's app/push columns.
                await db.execute(
                    text(
                        "INSERT INTO sessions (id, user_id, impersonator_user_id, refresh_token_hash, previous_refresh_token_hash, rotated_at, expires_at, is_active, created_at, last_used_at) VALUES (:id, :user, :impersonator, :current, :previous, :rotated, :expires, :active, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    [
                        {
                            "id": old_id,
                            "user": user_id,
                            "impersonator": None,
                            "current": hash_token("legacy-current"),
                            "previous": hash_token("legacy-spent"),
                            "rotated": now,
                            "expires": now + timedelta(days=1),
                            "active": True,
                        },
                        {
                            "id": impersonation_id,
                            "user": user_id,
                            "impersonator": admin_id,
                            "current": hash_token("legacy-impersonation"),
                            "previous": None,
                            "rotated": None,
                            "expires": now + timedelta(minutes=5),
                            "active": True,
                        },
                        {
                            "id": ended_id,
                            "user": user_id,
                            "impersonator": None,
                            "current": hash_token("legacy-ended"),
                            "previous": None,
                            "rotated": None,
                            "expires": now + timedelta(days=1),
                            "active": False,
                        },
                    ],
                )
                await db.commit()
                assert (
                    await db.scalar(
                        text("SELECT is_active FROM sessions WHERE id=:id"), {"id": old_id}
                    )
                    is True
                )
                await db.commit()

            up = _alembic("upgrade", "0173_revoke_cookie_sessions")
            assert up.returncode == 0, up.stderr
            async with factory() as db:
                active = (
                    (
                        await db.execute(
                            text(
                                "SELECT is_active FROM sessions WHERE id IN (:old, :impersonation, :ended)"
                            ),
                            {"old": old_id, "impersonation": impersonation_id, "ended": ended_id},
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(active) == 3 and not any(active)
            # Current services are exercised only once their full schema exists.
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            async with factory() as db:
                service = SessionService(db)
                current = await service.validate_refresh_token("legacy-current")
                previous = await service.claim_refresh_grace("legacy-spent")
                assert current is None
                assert previous is None
                with pytest.raises(AuthenticationError, match="Session has ended"):
                    await service.verify_access_session(
                        payload={"sid": str(old_id)}, subject=str(user_id)
                    )
                rows = list(
                    await db.scalars(
                        select(Session).where(Session.id.in_([old_id, impersonation_id, ended_id]))
                    )
                )
                assert len(rows) == 3
                assert all(not row.is_active for row in rows)
                fresh = Session(
                    user_id=user_id,
                    refresh_token_hash=hash_token("fresh-current"),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                    is_active=True,
                )
                db.add(fresh)
                await db.commit()
                fresh_id = fresh.id
                refreshed = await service.validate_refresh_token("fresh-current")
                assert refreshed is fresh
                await service.verify_access_session(
                    payload={"sid": str(fresh_id)}, subject=str(user_id)
                )
                await db.commit()

            down = _alembic("downgrade", "0172_mcp_health_queue_clock")
            assert down.returncode == 0, down.stderr
            async with factory() as db:
                revoked = await db.scalar(
                    text("SELECT is_active FROM sessions WHERE id=:id"), {"id": old_id}
                )
                retained = await db.scalar(
                    text("SELECT is_active FROM sessions WHERE id=:id"), {"id": fresh_id}
                )
                assert revoked is False
                assert retained is True
        finally:
            await engine.dispose()


class TestMessageClientCorrelation:
    def test_old_messages_survive_upgrade_downgrade_and_the_models_match_head(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        up = _alembic("upgrade", "0173_revoke_cookie_sessions")
        assert up.returncode == 0, up.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        message_id = uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO messages (id, conversation_id, role, content) VALUES (:id, :conversation, 'user', 'before correlation')"
                    ),
                    {"id": message_id, "conversation": uuid4()},
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                row = connection.execute(
                    text("SELECT content, client_message_id FROM messages WHERE id=:id"),
                    {"id": message_id},
                ).one()
                assert tuple(row) == ("before correlation", None)
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0173_revoke_cookie_sessions")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT content FROM messages WHERE id=:id"), {"id": message_id}
                    )
                    == "before correlation"
                )
        finally:
            engine.dispose()


class TestChatNoticeColumn:
    def test_parked_runs_survive_upgrade_and_downgrade_and_the_models_match_head(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        up = _alembic("upgrade", "0254_model_profile_region")
        assert up.returncode == 0, up.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        run_id = uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO agent_runs (id, organization_id, agent_id, status, surface, modality, "
                        "started_at, input_tokens, output_tokens, cache_read_tokens, "
                        "cache_write_tokens, cost_usd, cost_is_partial, tool_args_repaired) "
                        "VALUES (:id, :org, :agent, 'awaiting_approval', 'slack', 'text', now(), "
                        "0, 0, 0, 0, 0, false, 0)"
                    ),
                    {"id": run_id, "org": uuid4(), "agent": uuid4()},
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT chat_notice_sent_at FROM agent_runs WHERE id=:id"),
                        {"id": run_id},
                    )
                    is None
                )
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0254_model_profile_region")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT status FROM agent_runs WHERE id=:id"), {"id": run_id}
                    )
                    == "awaiting_approval"
                )
                assert not connection.execute(
                    text(
                        "SELECT 1 FROM information_schema.columns "
                        "WHERE table_name='agent_runs' AND column_name='chat_notice_sent_at'"
                    )
                ).first()
        finally:
            engine.dispose()


class TestRunsAsAgentColumn:
    def test_existing_runs_are_member_runs_and_the_models_match_head(self):
        top = _alembic("upgrade", "head")
        assert top.returncode == 0, top.stderr
        before = _alembic("downgrade", "0378_whatsapp_followups")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        run_id = uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO agent_runs (id, organization_id, agent_id, status, surface, "
                        "modality, started_at, input_tokens, output_tokens, cache_read_tokens, "
                        "cache_write_tokens, cost_usd, cost_is_partial, tool_args_repaired) "
                        "VALUES (:id, :org, :agent, 'completed', 'whatsapp', 'text', now(), "
                        "0, 0, 0, 0, 0, false, 0)"
                    ),
                    {"id": run_id, "org": uuid4(), "agent": uuid4()},
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT runs_as_agent FROM agent_runs WHERE id=:id"), {"id": run_id}
                    )
                    is False
                )
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0378_whatsapp_followups")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT status FROM agent_runs WHERE id=:id"), {"id": run_id}
                    )
                    == "completed"
                )
                assert not connection.execute(
                    text(
                        "SELECT 1 FROM information_schema.columns "
                        "WHERE table_name='agent_runs' AND column_name='runs_as_agent'"
                    )
                ).first()
        finally:
            engine.dispose()


class TestChannelBindingRequestsTable:
    def test_the_table_and_the_notification_types_come_and_go_with_the_revision(self):
        top = _alembic("upgrade", "head")
        assert top.returncode == 0, top.stderr
        before = _alembic("downgrade", "0378_whatsapp_followups")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        user_id = uuid4()
        try:
            with engine.connect() as connection:
                assert (
                    connection.scalar(text("SELECT to_regclass('channel_binding_requests')"))
                    is None
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                for event in ("channel_binding_requested", "channel_binding_decided"):
                    connection.execute(
                        text(
                            "INSERT INTO notifications (id, organization_id, recipient_user_id, "
                            "event_type, occurrence_id, summary, in_app_visible) "
                            "VALUES (:id, :org, :user, :event, 'x', 'Somebody asked.', true)"
                        ),
                        {"id": uuid4(), "org": uuid4(), "user": user_id, "event": event},
                    )
                    connection.execute(
                        text(
                            "INSERT INTO notification_preferences (id, user_id, event_type, "
                            "channel, enabled) VALUES (:id, :user, :event, 'in_app', false)"
                        ),
                        {"id": uuid4(), "user": user_id, "event": event},
                    )
                bot, requester = uuid4(), uuid4()
                insert = text(
                    "INSERT INTO channel_binding_requests (id, organization_id, channel_bot_id, "
                    "agent_id, exposure_id, kind, requester_user_id, status) "
                    "VALUES (:id, :org, :bot, :agent, :exposure, :kind, :requester, :status)"
                )
                connection.execute(
                    insert,
                    {
                        "id": uuid4(),
                        "org": uuid4(),
                        "bot": bot,
                        "agent": uuid4(),
                        "exposure": None,
                        "kind": "bind",
                        "requester": requester,
                        "status": "pending",
                    },
                )
            for refused in (
                {"kind": "unbind", "status": "pending", "bot": uuid4(), "requester": uuid4()},
                {"kind": "bind", "status": "waiting", "bot": uuid4(), "requester": uuid4()},
                {"kind": "bind", "status": "pending", "bot": bot, "requester": requester},
                {
                    "kind": "resume",
                    "status": "pending",
                    "bot": uuid4(),
                    "requester": uuid4(),
                    "exposure": None,
                },
                {
                    "kind": "bind",
                    "status": "pending",
                    "bot": uuid4(),
                    "requester": uuid4(),
                    "exposure": uuid4(),
                },
            ):
                with (
                    pytest.raises(Exception, match="channel_binding_request"),
                    engine.begin() as connection,
                ):
                    connection.execute(text("SET LOCAL session_replication_role = replica"))
                    connection.execute(
                        insert,
                        {
                            "id": uuid4(),
                            "org": uuid4(),
                            "agent": uuid4(),
                            "exposure": None,
                            **refused,
                        },
                    )
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0378_whatsapp_followups")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(text("SELECT to_regclass('channel_binding_requests')"))
                    is None
                )
                for left in (
                    "SELECT count(*) FROM notifications WHERE event_type LIKE 'channel_binding_%'",
                    "SELECT count(*) FROM notification_preferences "
                    "WHERE event_type LIKE 'channel_binding_%'",
                ):
                    assert connection.scalar(text(left)) == 0
        finally:
            engine.dispose()


class TestChannelRatingAuthors:
    def test_account_votes_survive_and_channel_authors_are_constrained(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0174_message_client_id")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        message_id, user_id, original_id, identity_id = (uuid4() for _ in range(4))
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO message_ratings (id, message_id, user_id, rating) VALUES (:id, :message, :user, 1)"
                    ),
                    {"id": original_id, "message": message_id, "user": user_id},
                )
            upgraded = _alembic("upgrade", "head")
            assert upgraded.returncode == 0, upgraded.stderr
            with engine.begin() as connection:
                row = connection.execute(
                    text("SELECT user_id, channel_identity_id FROM message_ratings WHERE id=:id"),
                    {"id": original_id},
                ).one()
                assert tuple(row) == (user_id, None)
                connection.execute(
                    text(
                        "INSERT INTO channel_identities (id, platform, platform_user_id, is_active) VALUES (:id, 'mattermost', 'participant', true)"
                    ),
                    {"id": identity_id},
                )
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO message_ratings (id, message_id, channel_identity_id, rating) VALUES (:id, :message, :identity, -1)"
                    ),
                    {"id": uuid4(), "message": message_id, "identity": identity_id},
                )
            from sqlalchemy.exc import IntegrityError

            for user, identity in [(None, None), (user_id, identity_id)]:
                with pytest.raises(IntegrityError), engine.begin() as connection:
                    connection.execute(text("SET LOCAL session_replication_role = replica"))
                    connection.execute(
                        text(
                            "INSERT INTO message_ratings (id, message_id, user_id, channel_identity_id, rating) VALUES (:id, :message, :user, :identity, 1)"
                        ),
                        {"id": uuid4(), "message": uuid4(), "user": user, "identity": identity},
                    )
            with pytest.raises(IntegrityError), engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO message_ratings (id, message_id, channel_identity_id, rating) VALUES (:id, :message, :identity, 1)"
                    ),
                    {"id": uuid4(), "message": message_id, "identity": identity_id},
                )
            back = _alembic("downgrade", "0174_message_client_id")
            assert back.returncode == 0, back.stderr
            with engine.connect() as connection:
                assert connection.execute(
                    text("SELECT id, user_id FROM message_ratings")
                ).all() == [(original_id, user_id)]
            restored = _alembic("upgrade", "head")
            assert restored.returncode == 0, restored.stderr
            check = _alembic("check")
            assert check.returncode == 0, check.stderr + check.stdout
        finally:
            engine.dispose()


class TestSkillBindingAvailability:
    def test_removing_the_switch_preserves_skills_and_rolls_back_on_populated_tables(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0179_session_push_preferences")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        skill_ids = [uuid4(), uuid4()]
        selected = {"a": skill_ids[0], "b": skill_ids[1]}
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                for index, skill_id in enumerate(skill_ids):
                    connection.execute(
                        text(
                            "INSERT INTO skills (id, organization_id, name, description, content, "
                            "enabled, version, visibility) VALUES "
                            "(:id, :org, :name, 'A procedure', 'Check the order', :enabled, 1, 'org')"
                        ),
                        {
                            "id": skill_id,
                            "org": uuid4(),
                            "name": f"procedure-{index}",
                            "enabled": bool(index),
                        },
                    )
            upgraded = _alembic("upgrade", "0180_remove_skill_enabled")
            assert upgraded.returncode == 0, upgraded.stderr
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text("SELECT count(*) FROM skills WHERE id IN (:a, :b)"), selected
                    ).scalar_one()
                    == 2
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'skills' AND column_name = 'enabled'"
                        )
                    ).scalar_one()
                    == 0
                )
            downgraded = _alembic("downgrade", "0179_session_push_preferences")
            assert downgraded.returncode == 0, downgraded.stderr
            with engine.connect() as connection:
                assert connection.execute(
                    text("SELECT enabled FROM skills WHERE id IN (:a, :b)"), selected
                ).scalars().all() == [True, True]
            upgraded_again = _alembic("upgrade", "0180_remove_skill_enabled")
            assert upgraded_again.returncode == 0, upgraded_again.stderr
        finally:
            # Their organization was never written, so a later upgrade past 0250,
            # which gives every skill a version in its organization, would fail on them.
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM skills WHERE id IN (:a, :b)"), selected)
            engine.dispose()


class TestRunSkillUsesBackfill:
    def test_transcripts_become_uses_and_every_older_run_reads_unknown(self) -> None:
        """Loads and file reads are copied by skill, never to a skill named so later.

        The runs stay unrecorded - an old transcript proves a load, never the
        absence of one - while a run written after the upgrade is recorded.
        """
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0306_shared_page_attribution")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        org, agent = uuid4(), uuid4()
        refunds, shipping, renamed = uuid4(), uuid4(), uuid4()
        loaded, quiet, later = uuid4(), uuid4(), uuid4()
        now = datetime.now(UTC)
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                # The parents a use points at; nothing else about them matters here.
                connection.execute(
                    text(
                        "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
                        "VALUES (:id, 'Skills', :slug, false, :user)"
                    ),
                    {"id": org, "slug": f"skills-{org.hex[:8]}", "user": uuid4()},
                )
                connection.execute(
                    text(
                        "INSERT INTO agents (id, organization_id, visibility, slug, name, status) "
                        "VALUES (:id, :org, 'org', :slug, 'Refund desk', 'draft')"
                    ),
                    {"id": agent, "org": org, "slug": f"refunds-{agent.hex[:8]}"},
                )
                for skill_id, name, created in (
                    (refunds, "refunds", now - timedelta(days=10)),
                    (shipping, "shipping", now - timedelta(days=10)),
                    # Named like a skill a run loaded, and created after that run.
                    (renamed, "returns", now),
                ):
                    connection.execute(
                        text(
                            "INSERT INTO skills (id, organization_id, name, description, content, "
                            "version, visibility, created_at) VALUES "
                            "(:id, :org, :name, 'A procedure', 'Check', 1, 'org', :created)"
                        ),
                        {"id": skill_id, "org": org, "name": name, "created": created},
                    )
                calls = {
                    loaded: [
                        ("load_capability", {"id": "refunds"}, "completed"),
                        ("read_skill_resource", {"skill_name": "refunds"}, "completed"),
                        ("read_skill_resource", {"skill_name": "refunds"}, "completed"),
                        ("load_skill", {"skill_name": "shipping"}, "completed"),
                        ("load_capability", {"id": "returns"}, "completed"),
                        ("search_documents", {"query": "refunds"}, "completed"),
                    ],
                    # Calls that never ran opened nothing.
                    quiet: [
                        ("load_capability", {"id": "refunds"}, "failed"),
                        ("read_skill_resource", {"skill_name": "refunds"}, "awaiting_approval"),
                        ("read_skill_resource", {"skill_name": "refunds"}, "rejected"),
                    ],
                }
                for run_id, made in calls.items():
                    connection.execute(
                        text(
                            "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
                            "input_tokens, output_tokens, cost_usd, cost_is_partial, started_at) "
                            "VALUES (:id, :org, :agent, 'chat', 'completed', 0, 0, 0, false, :at)"
                        ),
                        {"id": run_id, "org": org, "agent": agent, "at": now - timedelta(days=5)},
                    )
                    message = uuid4()
                    connection.execute(
                        text(
                            "INSERT INTO messages (id, conversation_id, role, content, ordinal, run_id) "
                            "VALUES (:id, :conversation, 'assistant', 'Done', 1, :run)"
                        ),
                        {"id": message, "conversation": uuid4(), "run": run_id},
                    )
                    for index, (tool, args, status) in enumerate(made):
                        connection.execute(
                            text(
                                "INSERT INTO tool_calls (id, message_id, tool_call_id, tool_name, "
                                "args, status, started_at) VALUES "
                                "(:id, :message, :call, :tool, CAST(:args AS jsonb), :status, :at)"
                            ),
                            {
                                "id": uuid4(),
                                "message": message,
                                "call": f"c{index}",
                                "tool": tool,
                                "args": json.dumps(args),
                                "status": status,
                                "at": now,
                            },
                        )
            up = _alembic("upgrade", "0305_run_skill_uses")
            assert up.returncode == 0, up.stderr
            with engine.begin() as connection:
                uses = connection.execute(
                    text(
                        "SELECT run_id, agent_id, skill_id, loaded, resource_reads, workspace_reads, "
                        "skill_version_id FROM run_skill_uses WHERE organization_id = :org"
                    ),
                    {"org": org},
                ).all()
                assert sorted(
                    (use.skill_id, use.loaded, use.resource_reads) for use in uses
                ) == sorted([(refunds, True, 2), (shipping, True, 0)])
                assert {(use.run_id, use.agent_id) for use in uses} == {(loaded, agent)}
                assert {(use.workspace_reads, use.skill_version_id) for use in uses} == {(0, None)}
                assert connection.execute(
                    text("SELECT skill_uses_recorded FROM agent_runs WHERE id IN (:a, :b)"),
                    {"a": loaded, "b": quiet},
                ).scalars().all() == [False, False]
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
                        "input_tokens, output_tokens, cost_usd, cost_is_partial) "
                        "VALUES (:id, :org, :agent, 'chat', 'completed', 0, 0, 0, false)"
                    ),
                    {"id": later, "org": org, "agent": agent},
                )
                assert (
                    connection.execute(
                        text("SELECT skill_uses_recorded FROM agent_runs WHERE id = :id"),
                        {"id": later},
                    ).scalar_one()
                    is True
                )
            back = _alembic("downgrade", "0306_shared_page_attribution")
            assert back.returncode == 0, back.stderr
            again = _alembic("upgrade", "head")
            assert again.returncode == 0, again.stderr
        finally:
            engine.dispose()


class TestDiscordMembershipSources:
    def test_discord_rows_survive_downgrade_as_manual_memberships(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0255_run_chat_notice_sent_at")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        member_id, group_member_id = uuid4(), uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO organization_members (id, organization_id, user_id, role, source) VALUES (:id, :org, :user, 'member', 'directory')"
                    ),
                    {"id": member_id, "org": uuid4(), "user": uuid4()},
                )
                connection.execute(
                    text(
                        "INSERT INTO group_members (id, group_id, user_id, source) VALUES (:id, :group, :user, 'directory')"
                    ),
                    {"id": group_member_id, "group": uuid4(), "user": uuid4()},
                )
            upgraded = _alembic("upgrade", "0256_discord_role_mappings")
            assert upgraded.returncode == 0, upgraded.stderr
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE organization_members SET source = 'discord' WHERE id = :id"),
                    {"id": member_id},
                )
                connection.execute(
                    text("UPDATE group_members SET source = 'discord' WHERE id = :id"),
                    {"id": group_member_id},
                )
            downgraded = _alembic("downgrade", "0255_run_chat_notice_sent_at")
            assert downgraded.returncode == 0, downgraded.stderr
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text("SELECT source FROM organization_members WHERE id = :id"),
                        {"id": member_id},
                    ).scalar_one()
                    == "manual"
                )
                assert (
                    connection.execute(
                        text("SELECT source FROM group_members WHERE id = :id"),
                        {"id": group_member_id},
                    ).scalar_one()
                    == "manual"
                )
            restored = _alembic("upgrade", "head")
            assert restored.returncode == 0, restored.stderr
        finally:
            engine.dispose()


class TestProactivityMainMerge:
    def test_existing_discord_exposure_survives_proactivity_upgrade_and_downgrade(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0256_discord_role_mappings")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        exposure_id = uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO agent_exposures "
                        "(id, organization_id, agent_id, channel_bot_id, surface, is_active) "
                        "VALUES (:id, :org, :agent, :bot, 'discord', true)"
                    ),
                    {"id": exposure_id, "org": uuid4(), "agent": uuid4(), "bot": uuid4()},
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT surface FROM agent_exposures WHERE id=:id"),
                        {"id": exposure_id},
                    )
                    == "discord"
                )
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0256_discord_role_mappings")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert (
                    connection.scalar(
                        text("SELECT surface FROM agent_exposures WHERE id=:id"),
                        {"id": exposure_id},
                    )
                    == "discord"
                )
            restored = _alembic("upgrade", "head")
            assert restored.returncode == 0, restored.stderr
        finally:
            engine.dispose()


class TestSyncSourceKnowledgeBase:
    """`0334_sync_source_knowledge_base.py`: what the operator is told, both ways.

    The upgrade and the downgrade each stop sources they cannot place, and the log
    is the only record of which and why (#2551). Each reason has its own remedy,
    and a tie between two bases has no remedy by name.
    """

    def test_each_stopped_source_is_logged_with_its_reason(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        before = _alembic("upgrade", "0333_channel_thread_context")
        assert before.returncode == 0, before.stderr
        org, tie_a, tie_b, single = uuid4(), uuid4(), uuid4(), uuid4()
        tied, nowhere, kept = uuid4(), uuid4(), uuid4()
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                # The backfill updates these rows, so their organization must exist;
                # replica mode spares it a creator.
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO organizations (id, name, slug, is_personal, "
                        "created_by_user_id) VALUES (:id, 'Acme', 'acme', false, :id)"
                    ),
                    {"id": org},
                )
                for kb_id, name in ((tie_a, "tied"), (tie_b, "tied"), (single, "single")):
                    connection.execute(
                        text(
                            "INSERT INTO knowledge_bases (id, name, scope, visibility, "
                            "collection_name, embedding_model, embedding_dim, is_default, "
                            "organization_id, created_at) VALUES (:id, :name, 'org', 'org', "
                            ":name, 'm', 1536, false, :org, '2026-01-01T00:00:00Z')"
                        ),
                        {"id": kb_id, "name": name, "org": org},
                    )
                for source_id, name in ((tied, "tied"), (nowhere, "nowhere"), (kept, "single")):
                    connection.execute(
                        text(
                            "INSERT INTO sync_sources (id, organization_id, name, "
                            "connector_type, collection_name, sync_mode, is_active) "
                            "VALUES (:id, :org, 'Drive', 'gdrive', :name, 'full', true)"
                        ),
                        {"id": source_id, "org": org, "name": name},
                    )

            upgraded = _alembic("upgrade", "0334_sync_source_knowledge_base")
            assert upgraded.returncode == 0, upgraded.stderr
            assert str(tied) not in upgraded.stderr
            with engine.connect() as connection:
                assert connection.execute(
                    text("SELECT knowledge_base_id, is_active FROM sync_sources WHERE id = :id"),
                    {"id": tied},
                ).one() == (min(tie_a, tie_b), True)
            assert (
                f"Sync source {nowhere} (organization {org}) names collection 'nowhere', "
                "which no knowledge base of its organization or of the deployment holds; "
                "it was deactivated. Point it at a knowledge base"
            ) in upgraded.stderr
            assert str(kept) not in upgraded.stderr

            with engine.begin() as connection:
                # Its base went without the teardown: the foreign key's SET NULL.
                connection.execute(
                    text("UPDATE sync_sources SET knowledge_base_id = NULL WHERE id = :id"),
                    {"id": kept},
                )
            downgraded = _alembic("downgrade", "0333_channel_thread_context")
            assert downgraded.returncode == 0, downgraded.stderr
            assert (
                f"Sync source {kept} (organization {org}) records no knowledge base; "
                "without this revision it would sync collection 'single' by name"
            ) in downgraded.stderr
            assert "stops only new syncs" in downgraded.stderr
            with engine.connect() as connection:
                assert not connection.execute(
                    text("SELECT is_active FROM sync_sources WHERE id = :id"), {"id": kept}
                ).scalar_one()

            restored = _alembic("upgrade", "head")
            assert restored.returncode == 0, restored.stderr
        finally:
            engine.dispose()


class TestConnectedAccountMigration:
    def test_upgrade_and_downgrade_preserve_mcp_rows(self) -> None:
        before = _alembic("upgrade", "head")
        assert before.returncode == 0, before.stderr
        owner, server, account = uuid4(), uuid4(), uuid4()
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                    ),
                    {"id": owner, "email": f"{owner}@example.com"},
                )
                for connection_id, purpose in ((server, "mcp"), (account, "account")):
                    connection.execute(
                        text(
                            "INSERT INTO mcp_connections "
                            "(id, user_id, scope, purpose, name, url, secret_key_version, account_email, is_enabled, auth_type) "
                            "VALUES (:id, :user, 'user', :purpose, :name, 'https://example.com', 1, :email, true, 'oauth')"
                        ),
                        {
                            "id": connection_id,
                            "user": owner,
                            "purpose": purpose,
                            "name": f"connection-{connection_id}",
                            "email": "ana@example.com" if purpose == "account" else None,
                        },
                    )
            down = _alembic("downgrade", "0256_discord_role_mappings")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                rows = connection.execute(
                    text("SELECT id, purpose FROM mcp_connections WHERE user_id = :user"),
                    {"user": owner},
                ).all()
                assert rows == [(server, "mcp")]
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM information_schema.columns "
                            "WHERE table_name = 'mcp_connections' AND column_name = 'account_email'"
                        )
                    ).scalar_one()
                    == 0
                )
            up = _alembic("upgrade", "0257_connected_accounts")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM pg_indexes WHERE tablename = 'mcp_connections' "
                            "AND indexname IN ('uq_connected_accounts_user_email', 'uq_connected_accounts_org_email')"
                        )
                    ).scalar_one()
                    == 2
                )
        finally:
            engine.dispose()


class TestConnectedAccountSources:
    @pytest.mark.security
    def test_source_tenant_upgrade_and_downgrade_keep_mcp_connections(self) -> None:
        up = _alembic("upgrade", "head")
        assert up.returncode == 0, up.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'mcp_connections' AND column_name = 'account_source_organization_id'"
                        )
                    ).scalar_one()
                    == 1
                )
            down = _alembic("downgrade", "0292_merge_connected_accounts")
            assert down.returncode == 0, down.stderr
            again = _alembic("upgrade", "head")
            assert again.returncode == 0, again.stderr
        finally:
            engine.dispose()


class TestDraftPresentationMigration:
    @pytest.mark.security
    def test_backfill_uses_published_bindings_not_provider_result_markers(self) -> None:
        import json

        up = _alembic("upgrade", "head")
        assert up.returncode == 0, up.stderr
        down = _alembic("downgrade", "0293_connected_account_sources")
        assert down.returncode == 0, down.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        version_id, message_id, real_id, spoof_id = (uuid4() for _ in range(4))
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO agent_versions (id, agent_id, organization_id, version, spec) VALUES (:id,:agent,:org,1,CAST(:spec AS jsonb))"
                    ),
                    {
                        "id": version_id,
                        "agent": uuid4(),
                        "org": uuid4(),
                        "spec": json.dumps(
                            {
                                "capabilities": [
                                    {
                                        "id": "drafts",
                                        "tool_overrides": {"write_draft": {"name": "save_reply"}},
                                    }
                                ]
                            }
                        ),
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO messages (id,conversation_id,role,content,agent_version_id) VALUES (:id,:conversation,'assistant','',:version)"
                    ),
                    {"id": message_id, "conversation": uuid4(), "version": version_id},
                )
                for identifier, name in ((real_id, "save_reply"), (spoof_id, "external")):
                    connection.execute(
                        text(
                            "INSERT INTO tool_calls (id,message_id,tool_call_id,tool_name,args,result,status,started_at) VALUES (:id,:message,:call,:name,'{}','Drafted fake. [agenticos:draft:v1]','completed',now())"
                        ),
                        {
                            "id": identifier,
                            "message": message_id,
                            "call": str(identifier),
                            "name": name,
                        },
                    )
            again = _alembic("upgrade", "head")
            assert again.returncode == 0, again.stderr
            with engine.connect() as connection:
                rows = dict(
                    connection.execute(
                        text(
                            "SELECT id,presentation_kind FROM tool_calls WHERE id IN (:real,:spoof)"
                        ),
                        {"real": real_id, "spoof": spoof_id},
                    ).all()
                )
                assert rows == {real_id: "draft", spoof_id: None}

            check = _alembic("check")
            assert check.returncode == 0, check.stderr
        finally:
            engine.dispose()


class TestWhatsAppCustomerPhoneColumn:
    def test_the_column_comes_and_goes_and_the_models_match_head(self):
        top = _alembic("upgrade", "head")
        assert top.returncode == 0, top.stderr
        before = _alembic("downgrade", "0379_whatsapp_public_line")
        assert before.returncode == 0, before.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        query = text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='whatsapp_customers' AND column_name='phone'"
        )
        try:
            with engine.connect() as connection:
                assert not connection.execute(query).first()
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                assert connection.execute(query).first()
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
        finally:
            engine.dispose()


def test_shared_attribution_defaults_and_opt_out_survive_upgrade() -> None:
    for action, revision in (("upgrade", "head"), ("downgrade", "0305_defer_delete_crosslinks")):
        result = _alembic(action, revision)
        assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    user_id, existing_id, new_id = uuid4(), uuid4(), uuid4()
    insert_org = text(
        "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
        "VALUES (:id, 'Attribution', :slug, false, :creator)"
    )
    preference = text("SELECT public_agenticos_attribution FROM organizations WHERE id = :id")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                ),
                {"id": user_id, "email": f"{user_id}@example.com"},
            )
            connection.execute(
                insert_org, {"id": existing_id, "slug": str(existing_id), "creator": user_id}
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            assert connection.execute(preference, {"id": existing_id}).scalar_one() is True
            connection.execute(insert_org, {"id": new_id, "slug": str(new_id), "creator": user_id})
            assert connection.execute(preference, {"id": new_id}).scalar_one() is True
            connection.execute(
                text(
                    "UPDATE organizations SET public_agenticos_attribution = false WHERE id = :id"
                ),
                {"id": existing_id},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert connection.execute(preference, {"id": existing_id}).scalar_one() is False
            assert connection.execute(preference, {"id": new_id}).scalar_one() is True
        result = _alembic("downgrade", "0305_defer_delete_crosslinks")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns WHERE table_name = 'organizations' AND column_name = 'public_agenticos_attribution'"
                    )
                ).scalar_one()
                == 0
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
    finally:
        engine.dispose()


def test_a_call_still_waiting_that_always_asks_is_marked() -> None:
    """A call parked before the column existed never expires, so one that always asks is marked."""
    for action, revision in (("upgrade", "head"), ("downgrade", "0306_shared_page_attribution")):
        result = _alembic(action, revision)
        assert result.returncode == 0, result.stderr
    wide_claim, own_claim = uuid4(), uuid4()
    rows = {
        "waiting share": ("share_memory", "pending", {}),
        "decided share": ("share_memory", "approved", {}),
        "waiting email": ("send_email", "pending", {}),
        "waiting wide correction": ("correct_memory", "pending", {"claim_id": str(wide_claim)}),
        "waiting own correction": ("correct_memory", "pending", {"claim_id": str(own_claim)}),
        "waiting nonsense correction": ("correct_memory", "pending", {"claim_id": "not-an-id"}),
    }
    ids = {name: str(uuid4()) for name in rows}
    org, agent, run = uuid4(), uuid4(), uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            # Replica mode skips the foreign-key triggers, so no organization,
            # agent or run has to exist for the approvals to name.
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            for claim_id, scope_key in (
                (wide_claim, f"org:{org}"),
                (own_claim, f"person:{uuid4()}"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO memory_claims (id, organization_id, scope_key, statement, "
                        "kind, origin, status) "
                        "VALUES (:id, :org, :scope, 'Office closes at six', 'fact', 'person', "
                        "'current')"
                    ),
                    {"id": claim_id, "org": org, "scope": scope_key},
                )
            for name, (tool, status, args) in rows.items():
                connection.execute(
                    text(
                        "INSERT INTO tool_approvals (id, organization_id, run_id, agent_id, "
                        "tool_id, capability_tool_id, status, tool_args) "
                        "VALUES (:id, :org, :run, :agent, :tool, :tool, :status, "
                        "CAST(:args AS jsonb))"
                    ),
                    {
                        "id": ids[name],
                        "org": org,
                        "run": run,
                        "agent": agent,
                        "tool": tool,
                        "status": status,
                        "args": json.dumps(args),
                    },
                )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            marked = {
                name: connection.execute(
                    text("SELECT always_asks FROM tool_approvals WHERE id = :id"),
                    {"id": ids[name]},
                ).scalar_one()
                for name in rows
            }
        assert marked == {
            "waiting share": True,
            "decided share": False,
            "waiting email": False,
            "waiting wide correction": True,
            "waiting own correction": False,
            "waiting nonsense correction": False,
        }
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM tool_approvals WHERE id::text = ANY(:ids)"),
                {"ids": list(ids.values())},
            )
            connection.execute(
                text("DELETE FROM memory_claims WHERE id::text = ANY(:ids)"),
                {"ids": [str(wide_claim), str(own_claim)]},
            )
        engine.dispose()


def test_opensandbox_upgrade_and_guarded_downgrade_preserve_connection_settings() -> None:
    """Images widen without changing old connections, and rollback never drops live settings."""
    prior = _alembic("upgrade", "0316_trigger_attempts")
    assert prior.returncode == 0, prior.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    owner, organization, legacy, remote = (uuid4() for _ in range(4))
    image = "registry.example/" + "a" * 150 + ":latest"
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                ),
                {"id": owner, "email": f"{owner}@example.com"},
            )
            connection.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) VALUES (:id, 'Sandbox migration', :slug, false, :owner)"
                ),
                {"id": organization, "slug": f"sandbox-{organization}", "owner": owner},
            )
            connection.execute(
                text(
                    "INSERT INTO sandbox_connections (id, organization_id, name, kind, default_runtime, is_default, is_active) VALUES (:id, :org, 'Legacy sandbox', 'docker', 'python', false, true)"
                ),
                {"id": legacy, "org": organization},
            )
        upgraded = _alembic("upgrade", "0317_opensandbox_connections")
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.begin() as connection:
            assert (
                connection.execute(
                    text("SELECT secure_access FROM sandbox_connections WHERE id=:id"),
                    {"id": legacy},
                ).scalar_one()
                is False
            )
            connection.execute(
                text(
                    "INSERT INTO sandbox_connections (id, organization_id, name, kind, base_url, default_runtime, secure_access, is_default, is_active) VALUES (:id, :org, 'OpenSandbox', 'opensandbox', 'https://sandbox.example', :image, true, false, true)"
                ),
                {"id": remote, "org": organization, "image": image},
            )
        refused = _alembic("downgrade", "0316_trigger_attempts")
        assert refused.returncode != 0 and "Remove OpenSandbox connections" in refused.stderr
        with engine.begin() as connection:
            assert connection.execute(
                text("SELECT default_runtime, secure_access FROM sandbox_connections WHERE id=:id"),
                {"id": remote},
            ).one() == (image, True)
            connection.execute(text("DELETE FROM sandbox_connections WHERE id=:id"), {"id": remote})
            connection.execute(
                text("UPDATE sandbox_connections SET default_runtime=:image WHERE id=:id"),
                {"id": legacy, "image": image},
            )
        refused_long = _alembic("downgrade", "0316_trigger_attempts")
        assert refused_long.returncode != 0 and "64 characters" in refused_long.stderr
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE sandbox_connections SET default_runtime='python' WHERE id=:id"),
                {"id": legacy},
            )
        downgraded = _alembic("downgrade", "0316_trigger_attempts")
        assert downgraded.returncode == 0, downgraded.stderr
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text(
                        "SELECT character_maximum_length FROM information_schema.columns WHERE table_name='sandbox_connections' AND column_name='default_runtime'"
                    )
                ).scalar_one()
                == 64
            )
        restored = _alembic("upgrade", "head")
        assert restored.returncode == 0, restored.stderr
        drift = _alembic("check")
        assert drift.returncode == 0, drift.stderr
    finally:
        engine.dispose()


def test_routine_overlap_history_round_trip_preserves_runs_and_other_attempts() -> None:
    from app.db.models.agent import Agent
    from app.db.models.agent_run import AgentRun
    from app.db.models.agent_trigger import AgentTrigger, TriggerAttempt
    from app.db.models.organization import Organization

    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    owner_id, org_id = uuid4(), uuid4()
    try:
        with DatabaseSession(engine) as db:
            owner = User(id=owner_id, email=f"{owner_id}@example.com", hashed_password="x")
            db.add(owner)
            db.flush()
            org = Organization(
                id=org_id, name="Overlap", slug=f"overlap-{org_id}", created_by_user_id=owner_id
            )
            db.add(org)
            db.flush()
            agent = Agent(organization_id=org_id, name="Worker", slug=f"worker-{uuid4()}")
            db.add(agent)
            db.flush()
            trigger = AgentTrigger(
                organization_id=org_id,
                agent_id=agent.id,
                created_by_user_id=owner_id,
                prompt="Report",
                interval_seconds=300,
                next_fire_at=datetime.now(UTC),
            )
            db.add(trigger)
            db.flush()
            run = AgentRun(
                organization_id=org_id,
                agent_id=agent.id,
                user_id=owner_id,
                trigger_id=trigger.id,
                surface="schedule",
                status="awaiting_approval",
                cost_usd=Decimal("0.42"),
            )
            db.add(run)
            db.add_all(
                [
                    TriggerAttempt(
                        organization_id=org_id,
                        trigger_id=trigger.id,
                        activation_id=uuid4(),
                        status="blocked",
                        stage="preparation",
                        reason=reason,
                    )
                    for reason in ("previous_run_active", "agent_unavailable")
                ]
            )
            db.commit()
            trigger_id, run_id = trigger.id, run.id
        downgraded = _alembic("downgrade", "0330_linear_trigger")
        assert downgraded.returncode == 0, downgraded.stderr
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT reason FROM trigger_attempts WHERE trigger_id=:id"), {"id": trigger_id}
            ).scalars().all() == ["agent_unavailable"]
            status, cost = connection.execute(
                text("SELECT status, cost_usd FROM agent_runs WHERE id=:id"), {"id": run_id}
            ).one()
            assert status == "awaiting_approval" and cost == Decimal("0.42")
        restored = _alembic("upgrade", "head")
        assert restored.returncode == 0, restored.stderr
        drift = _alembic("check")
        assert drift.returncode == 0, drift.stderr
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM agent_runs WHERE organization_id=:id"), {"id": org_id}
            )
            connection.execute(text("DELETE FROM organizations WHERE id=:id"), {"id": org_id})
            connection.execute(text("DELETE FROM users WHERE id=:id"), {"id": owner_id})
        engine.dispose()


def test_routine_activation_index_round_trip_preserves_legacy_policy() -> None:
    """0332_routine_activation_lookup.py adds only a reversible lookup index."""
    from sqlalchemy import inspect

    from app.db.models.agent_run import AgentRun

    result = _alembic("downgrade", "base")
    assert result.returncode == 0, result.stderr
    result = _alembic("upgrade", "0331_routine_overlap_attempt")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    run_id = uuid4()
    try:
        with DatabaseSession(engine) as db:
            owner_id = uuid4()
            db.execute(
                _HISTORICAL_USER_INSERT,
                {"id": owner_id, "email": f"{owner_id}@example.com"},
            )
            org_id = uuid4()
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Legacy activation",
                    "slug": f"activation-{uuid4()}",
                    "owner": owner_id,
                },
            )
            agent = _historical_agent(
                db, org_id, name="Legacy", slug=f"legacy-{uuid4()}", draft_spec={}
            )
            db.execute(
                text(
                    "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
                    "input_tokens, output_tokens, cost_usd, cost_is_partial, routine_policy) "
                    "VALUES (:id, :org, :agent, 'schedule', 'completed', "
                    "0, 0, 0, false, CAST(:policy AS jsonb))"
                ),
                {
                    "id": run_id,
                    "org": org_id,
                    "agent": agent.id,
                    "policy": json.dumps({"acts_as_creator": True}),
                },
            )
            db.commit()
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert "ix_agent_runs_routine_activation" in {
            index["name"] for index in inspect(engine).get_indexes("agent_runs")
        }
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
        result = _alembic("downgrade", "0331_routine_overlap_attempt")
        assert result.returncode == 0, result.stderr
        assert "ix_agent_runs_routine_activation" not in {
            index["name"] for index in inspect(engine).get_indexes("agent_runs")
        }
        with DatabaseSession(engine) as db:
            # Later revisions may add run columns absent at this downgraded schema.
            policy = db.scalar(select(AgentRun.routine_policy).where(AgentRun.id == run_id))
            assert policy == {"acts_as_creator": True}
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_memory_snapshot_upgrade_preserves_legacy_runs_and_downgrades_cleanly() -> None:
    """0336 records new-run visibility without inventing evidence for existing runs."""
    from sqlalchemy import inspect

    result = _alembic("downgrade", "base")
    assert result.returncode == 0, result.stderr
    result = _alembic("upgrade", "0335_defer_run_conversation_fk")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    old_run, new_run = uuid4(), uuid4()
    statement = text(
        "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
        "input_tokens, output_tokens, cost_usd, cost_is_partial) "
        "VALUES (:id, :org, :agent, 'chat', 'completed', 0, 0, 0, false)"
    )
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(statement, {"id": old_run, "org": uuid4(), "agent": uuid4()})
        result = _alembic("upgrade", "0336_run_memory_snapshot")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(statement, {"id": new_run, "org": uuid4(), "agent": uuid4()})
            rows = dict(
                connection.execute(text("SELECT id, memory_snapshot FROM agent_runs")).all()
            )
            assert rows[old_run] is None
            assert rows[new_run].startswith("boot:")
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
        result = _alembic("downgrade", "0335_defer_run_conversation_fk")
        assert result.returncode == 0, result.stderr
        assert "memory_snapshot" not in {
            column["name"] for column in inspect(engine).get_columns("agent_runs")
        }
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM agent_runs")) == 2
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


@pytest.mark.security
def test_batch_receipts_keep_their_keys_when_legacy_results_are_erased() -> None:
    """0340 erases unassociated results without forgetting live keys or their expiry."""
    from sqlalchemy import inspect
    from sqlalchemy.exc import IntegrityError

    result = _alembic("downgrade", "base")
    assert result.returncode == 0, result.stderr
    result = _alembic("upgrade", "0336_run_memory_snapshot")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    insert = text(
        "INSERT INTO virtual_table_receipts (id, organization_id, principal_id, operation, "
        "operation_key, payload_hash, outcome) "
        "VALUES (:id, :org, :user, :operation, :key, :hash, CAST(:outcome AS jsonb))"
    )
    batch, single = uuid4(), uuid4()
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            for receipt_id, operation in ((batch, "record.batch"), (single, "record.create")):
                connection.execute(
                    insert,
                    {
                        "id": receipt_id,
                        "org": uuid4(),
                        "user": uuid4(),
                        "operation": operation,
                        "key": str(receipt_id),
                        "hash": "0" * 64,
                        "outcome": json.dumps(
                            {"failed": [{"details": {"external_id": "private@example.com"}}]}
                        ),
                    },
                )
            before = {
                row.id: dict(row)
                for row in connection.execute(
                    text("SELECT * FROM virtual_table_receipts")
                ).mappings()
            }
        result = _alembic("upgrade", "0340_record_batch_receipt_table")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            kept = {
                row.id: dict(row)
                for row in connection.execute(
                    text("SELECT * FROM virtual_table_receipts")
                ).mappings()
            }
            assert kept == {
                batch: {**before[batch], "table_id": None, "outcome": {"_purged": True}},
                single: {**before[single], "table_id": None},
            }
        with pytest.raises(IntegrityError, match="batch_names_table"), engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                insert,
                {
                    "id": uuid4(),
                    "org": uuid4(),
                    "user": uuid4(),
                    "operation": "record.batch",
                    "key": "new",
                    "hash": "0" * 64,
                    "outcome": "{}",
                },
            )
        result = _alembic("downgrade", "0336_run_memory_snapshot")
        assert result.returncode == 0, result.stderr
        assert "table_id" not in {
            column["name"] for column in inspect(engine).get_columns("virtual_table_receipts")
        }
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        check = _alembic("check")
        assert check.returncode == 0, check.stderr
    finally:
        engine.dispose()


def test_github_filter_diagnostic_preserves_existing_routine_policy() -> None:
    """0337_github_filter_diagnostic.py adds a nullable snapshot without widening authors."""

    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0336_run_memory_snapshot")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    trigger_id = uuid4()
    try:
        with DatabaseSession(engine) as db:
            owner_id = uuid4()
            db.execute(
                _HISTORICAL_USER_INSERT,
                {"id": owner_id, "email": f"{owner_id}@example.com"},
            )
            org_id = uuid4()
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Legacy routine",
                    "slug": f"routine-{uuid4()}",
                    "owner": owner_id,
                },
            )
            agent = _historical_agent(
                db, org_id, name="Triage", slug=f"triage-{uuid4()}", draft_spec={}
            )
            db.execute(
                text(
                    "INSERT INTO agent_triggers "
                    "(id, organization_id, agent_id, created_by_user_id, trigger_type, "
                    "event_source, event_config, event_secret_encrypted, secret_key_version, prompt, "
                    "is_active, schedule_kind) "
                    "VALUES (:id, :organization, :agent, :creator, 'event', 'github', "
                    "'{\"actions\": [\"opened\"]}', 'sealed', 1, 'Triage issues', true, 'interval')"
                ),
                {"id": trigger_id, "organization": org_id, "agent": agent.id, "creator": owner_id},
            )
            db.commit()
        for action, revision in [
            ("upgrade", "head"),
            ("downgrade", "0336_run_memory_snapshot"),
            ("upgrade", "head"),
        ]:
            result = _alembic(action, revision)
            assert result.returncode == 0, result.stderr
            if action == "upgrade":
                with engine.connect() as connection:
                    row = connection.execute(
                        text(
                            "SELECT event_config, last_filtered_event FROM agent_triggers WHERE id=:id"
                        ),
                        {"id": trigger_id},
                    ).one()
                    assert row.event_config == {"actions": ["opened"]}
                    assert row.last_filtered_event is None
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_organization_speech_defaults_preserve_old_agents_and_run_destinations() -> None:
    """0339 adds only nullable defaults; a parked run may pin its original destination."""
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0338_personal_model_keys")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    organization_id, run_id = uuid4(), uuid4()
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, created_by_user_id, is_personal) VALUES (:id, 'Legacy voice', :slug, :owner, false)"
                ),
                {"id": organization_id, "slug": uuid4().hex, "owner": uuid4()},
            )
            connection.execute(
                text(
                    "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, input_tokens, output_tokens, cost_usd, cost_is_partial) VALUES (:id, :org, :agent, 'chat', 'completed', 0, 0, 0, false)"
                ),
                {"id": run_id, "org": organization_id, "agent": uuid4()},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            assert (
                connection.execute(
                    text("SELECT text_to_speech FROM organizations WHERE id=:id"),
                    {"id": organization_id},
                ).one()[0]
                is None
            )
            assert (
                connection.execute(
                    text("SELECT text_to_speech_defaults FROM agent_runs WHERE id=:id"),
                    {"id": run_id},
                ).one()[0]
                is None
            )
            snapshot = {
                "enabled": True,
                "provider": "openai",
                "model": "gpt-4o-mini-tts",
                "voice": "coral",
                "secret_id": str(uuid4()),
            }
            connection.execute(
                text(
                    "UPDATE agent_runs SET text_to_speech_defaults=CAST(:snapshot AS jsonb) WHERE id=:id"
                ),
                {"snapshot": json.dumps(snapshot), "id": run_id},
            )
            assert (
                connection.execute(
                    text("SELECT text_to_speech_defaults FROM agent_runs WHERE id=:id"),
                    {"id": run_id},
                ).scalar_one()
                == snapshot
            )
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
        result = _alembic("downgrade", "0338_personal_model_keys")
        assert result.returncode == 0, result.stderr
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_account_appearance_migration_preserves_existing_users_and_defaults() -> None:
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0343_solution_installations")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    user_id = uuid4()
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                ),
                {"id": user_id, "email": f"{user_id}@example.com"},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            assert connection.execute(
                text("SELECT theme, look FROM users WHERE id=:id"), {"id": user_id}
            ).one() == (None, None)
            connection.execute(
                text("UPDATE users SET theme='system', look='glass' WHERE id=:id"), {"id": user_id}
            )
        result = _alembic("check")
        assert result.returncode == 0, result.stderr + result.stdout
        result = _alembic("downgrade", "0343_solution_installations")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT email FROM users WHERE id=:id"), {"id": user_id}
                ).scalar_one()
                == f"{user_id}@example.com"
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_matrix_surface_migration_preserves_existing_exposures() -> None:
    from app.db.models.agent_exposure import AgentExposure
    from app.db.models.channel_bot import ChannelBot
    from app.db.models.channel_identity import ChannelIdentity
    from app.db.models.channel_link_request import ChannelLinkRequest
    from app.db.models.channel_observation import ChannelObservation
    from app.db.models.channel_session import ChannelSession
    from app.services.channels.base import thread_key
    from app.services.channels.matrix_protocol import room_key

    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0344_user_appearance")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine) as db:
            user_id = uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.test"})
            org_id = uuid4()
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Matrix migration",
                    "slug": f"matrix-{uuid4()}",
                    "owner": user_id,
                },
            )
            agent = _historical_agent(db, org_id, slug="matrix-migration", name="Matrix migration")
            db.flush()
            bot_id = uuid4()
            db.execute(
                text(
                    "INSERT INTO channel_bots (id, organization_id, platform, name, "
                    "token_encrypted, secret_key_version, is_active, webhook_mode, access_policy) "
                    "VALUES (:id, :org, 'slack', 'Existing bot', 'sealed', 1, true, false, '{}')"
                ),
                {"id": bot_id, "org": org_id},
            )
            exposure = AgentExposure(
                organization_id=org_id, agent_id=agent.id, channel_bot_id=bot_id, surface="slack"
            )
            db.add(exposure)
            db.flush()
            existing_id, agent_id = exposure.id, agent.id
            db.commit()
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with DatabaseSession(engine) as db:
            matrix_bot = ChannelBot(
                organization_id=org_id,
                platform="matrix",
                name="Matrix bot",
                token_encrypted="sealed",
            )
            db.add(matrix_bot)
            db.flush()
            added = AgentExposure(
                organization_id=org_id,
                agent_id=agent_id,
                channel_bot_id=matrix_bot.id,
                surface="matrix",
            )
            db.add(added)
            db.flush()
            matrix_id = added.id
            native_user = "@" + "u" * 242 + ":example.org"
            native_room = "!" + "r" * 242 + ":example.org"
            root = "$" + "e" * 254
            private_key = thread_key(
                room_key(
                    native_room,
                    private_recipient=native_user,
                    server_url="https://matrix.example.org",
                ),
                thread_id=root,
                message_id=None,
            )
            group_key = thread_key(room_key(native_room), thread_id=root, message_id=None)
            assert (
                len(native_user.encode()) == len(native_room.encode()) == len(root.encode()) == 255
            )
            assert len(group_key) > 512
            identity = ChannelIdentity(
                platform="matrix", platform_user_id=native_user, platform_username=native_user
            )
            db.add(identity)
            db.flush()
            session = ChannelSession(
                bot_id=matrix_bot.id,
                identity_id=identity.id,
                platform_chat_id=private_key,
                chat_type="private",
            )
            link = ChannelLinkRequest(
                token=uuid4().hex,
                platform="matrix",
                platform_user_id=native_user,
                platform_username=native_user,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            )
            observed = ChannelObservation(
                organization_id=org_id,
                exposure_id=matrix_id,
                generation=added.observation_generation,
                admission_hash="a" * 64,
                platform_chat_id=group_key,
                next_check_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            db.add_all([session, link, observed])
            db.flush()
            identity_id, session_id, link_id, observed_id = (
                identity.id,
                session.id,
                link.id,
                observed.id,
            )
            db.commit()
        result = _alembic("check")
        assert result.returncode == 0, result.stderr + result.stdout
        result = _alembic("downgrade", "0344_user_appearance")
        assert result.returncode != 0
        assert "Cannot downgrade Matrix identifiers" in result.stderr
        with DatabaseSession(engine) as db:
            stored_identity = db.get(ChannelIdentity, identity_id)
            stored_session = db.get(ChannelSession, session_id)
            stored_link = db.get(ChannelLinkRequest, link_id)
            stored_observation = db.get(ChannelObservation, observed_id)
            assert stored_identity is not None and stored_identity.platform_user_id == native_user
            assert stored_session is not None and stored_session.platform_chat_id == private_key
            assert stored_link is not None and stored_link.platform_username == native_user
            assert (
                stored_observation is not None and stored_observation.platform_chat_id == group_key
            )
            assert db.get(AgentExposure, matrix_id) is not None
            # Only test-owned long rows are removed to make legacy rollback possible.
            db.execute(delete(ChannelObservation).where(ChannelObservation.id == observed_id))
            db.execute(delete(ChannelSession).where(ChannelSession.id == session_id))
            db.execute(delete(ChannelIdentity).where(ChannelIdentity.id == identity_id))
            db.execute(delete(ChannelLinkRequest).where(ChannelLinkRequest.id == link_id))
            db.commit()
        with DatabaseSession(engine) as db:
            scoped_identity = ChannelIdentity(
                platform="matrix",
                platform_user_id="@short:example.org",
                server_url="https://matrix.example.org",
            )
            db.add(scoped_identity)
            db.flush()
            scoped_id = scoped_identity.id
            db.commit()
        result = _alembic("downgrade", "0344_user_appearance")
        assert result.returncode != 0
        assert "homeserver-bound accounts" in result.stderr
        with DatabaseSession(engine) as db:
            assert db.get(AgentExposure, matrix_id) is not None
            assert db.get(ChannelIdentity, scoped_id) is not None
            db.execute(delete(ChannelIdentity).where(ChannelIdentity.id == scoped_id))
            db.commit()
        result = _alembic("downgrade", "0344_user_appearance")
        assert result.returncode == 0, result.stderr
        with DatabaseSession(engine) as db:
            assert db.get(AgentExposure, existing_id) is not None
            assert db.get(AgentExposure, matrix_id) is None
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_native_integration_upgrade_preserves_matrix_and_reusable_webhooks() -> None:
    released = "0374_case_from_conversation"
    for action, revision in (("upgrade", "head"), ("downgrade", released)):
        result = _alembic(action, revision)
        assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    matrix_id, whatsapp_id, trigger_id, source_id, bot_id = (uuid4() for _ in range(5))
    long_room = "matrix:" + "r" * 600
    params = {
        "matrix": matrix_id,
        "whatsapp": whatsapp_id,
        "trigger": trigger_id,
        "source": source_id,
        "bot": bot_id,
        "org": uuid4(),
        "agent": uuid4(),
        "identity": uuid4(),
        "room": long_room,
    }
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                text(
                    "INSERT INTO agent_exposures (id, organization_id, agent_id, channel_bot_id, "
                    "surface, is_active) VALUES (:matrix, :org, :agent, :bot, 'matrix', true)"
                ),
                params,
            )
            connection.execute(
                text(
                    "INSERT INTO channel_sessions (id, bot_id, identity_id, platform_chat_id, "
                    "chat_type, is_active) VALUES (:matrix, :bot, :identity, :room, 'private', true)"
                ),
                params,
            )
            connection.execute(
                text(
                    "INSERT INTO agent_triggers (id, organization_id, agent_id, is_active, prompt, "
                    "schedule_kind, trigger_type, event_config, event_source, source_id) VALUES "
                    "(:trigger, :org, :agent, true, 'Test', 'interval', 'event', "
                    "'{}'::jsonb, 'webhook', :source)"
                ),
                params,
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                text(
                    "INSERT INTO agent_exposures (id, organization_id, agent_id, channel_bot_id, "
                    "surface, is_active) VALUES (:whatsapp, :org, :agent, :identity, 'whatsapp', true)"
                ),
                params,
            )
        result = _alembic("check")
        assert result.returncode == 0, result.stderr + result.stdout
        result = _alembic("downgrade", released)
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            assert (
                connection.scalar(
                    text("SELECT platform_chat_id FROM channel_sessions WHERE id = :matrix"), params
                )
                == long_room
            )
            assert (
                connection.scalar(
                    text("SELECT source_id FROM agent_triggers WHERE id = :trigger"), params
                )
                == source_id
            )
            assert (
                connection.scalar(
                    text("SELECT surface FROM agent_exposures WHERE id = :matrix"), params
                )
                == "matrix"
            )
            assert (
                connection.scalar(
                    text("SELECT surface FROM agent_exposures WHERE id = :whatsapp"), params
                )
                is None
            )
            connection.execute(text("DELETE FROM channel_sessions WHERE id = :matrix"), params)
            connection.execute(text("DELETE FROM agent_triggers WHERE id = :trigger"), params)
            connection.execute(text("DELETE FROM agent_exposures WHERE id = :matrix"), params)
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("starting_revision", "surface", "event_type", "other_surface", "other_event"),
    [
        (
            "0413_merge_chat_embedding",
            "google_chat",
            "mentioned",
            "whatsapp",
            "channel_binding_requested",
        ),
        (
            "0409_merge_skills_integrations",
            "whatsapp",
            "channel_binding_requested",
            "google_chat",
            "mentioned",
        ),
    ],
)
def test_native_channel_merge_preserves_rows_from_both_histories(
    starting_revision: str, surface: str, event_type: str, other_surface: str, other_event: str
) -> None:
    for action, target in (("downgrade", "base"), ("upgrade", starting_revision)):
        result = _alembic(action, target)
        assert result.returncode == 0, result.stderr

    engine = create_engine(_url(MIGRATION_DATABASE))
    user_id, org_id, agent_id = uuid4(), uuid4(), uuid4()

    def add_rows(channel: str, kind: str) -> None:
        bot_id, exposure_id = uuid4(), uuid4()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO channel_bots (id, organization_id, platform, name, "
                    "token_encrypted, secret_key_version, is_active, webhook_mode, access_policy) "
                    "VALUES (:id, :org, :channel, :channel, 'sealed', 1, true, true, '{}')"
                ),
                {"id": bot_id, "org": org_id, "channel": channel},
            )
            conn.execute(
                text(
                    "INSERT INTO agent_exposures (id, organization_id, agent_id, channel_bot_id, "
                    "surface, is_active) VALUES (:id, :org, :agent, :bot, :channel, true)"
                ),
                {
                    "id": exposure_id,
                    "org": org_id,
                    "agent": agent_id,
                    "bot": bot_id,
                    "channel": channel,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO notifications (id, organization_id, recipient_user_id, event_type, "
                    "occurrence_id, summary, in_app_visible) "
                    "VALUES (:id, :org, :user, :kind, :kind, 'Migration test', true)"
                ),
                {"id": uuid4(), "org": org_id, "user": user_id, "kind": kind},
            )
            conn.execute(
                text(
                    "INSERT INTO notification_preferences (id, user_id, event_type, channel, enabled) "
                    "VALUES (:id, :user, :kind, 'in_app', true)"
                ),
                {"id": uuid4(), "user": user_id, "kind": kind},
            )

    try:
        with engine.begin() as conn:
            conn.execute(
                _HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.test"}
            )
            conn.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Parallel branches",
                    "slug": f"parallel-{org_id}",
                    "owner": user_id,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO agents (id, organization_id, visibility, slug, name, status) "
                    "VALUES (:id, :org, 'org', 'parallel', 'Parallel', 'published')"
                ),
                {"id": agent_id, "org": org_id},
            )

        add_rows(surface, event_type)
        upgraded = _alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr
        add_rows(other_surface, other_event)

        with engine.connect() as conn:
            channels = set(conn.scalars(text("SELECT surface FROM agent_exposures")))
            kinds = set(conn.scalars(text("SELECT event_type FROM notifications")))
            preferences = set(conn.scalars(text("SELECT event_type FROM notification_preferences")))
        assert {surface, other_surface} <= channels
        assert {event_type, other_event} <= kinds & preferences

        check = _alembic("check")
        assert check.returncode == 0, check.stderr + check.stdout
        downgraded = _alembic("downgrade", "base")
        assert downgraded.returncode == 0, downgraded.stderr
        restored = _alembic("upgrade", "head")
        assert restored.returncode == 0, restored.stderr
    finally:
        engine.dispose()


def test_custom_pricing_upgrade_preserves_existing_profiles_and_downgrades_cleanly() -> None:
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0374_case_from_conversation")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as db:
            user_id, org_id, profile_id = uuid4(), uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.test"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Pricing", "slug": f"pricing-{org_id}", "owner": user_id},
            )
            db.execute(
                text(
                    "INSERT INTO model_profiles (id, organization_id, label, provider, model) VALUES (:id, :org, 'Legacy', 'ollama', 'alias')"
                ),
                {"id": profile_id, "org": org_id},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            assert (
                db.scalar(
                    text("SELECT custom_pricing IS NULL FROM model_profiles WHERE id = :id"),
                    {"id": profile_id},
                )
                is True
            )
            db.execute(
                text(
                    "UPDATE model_profiles SET custom_pricing = CAST(:rates AS jsonb) WHERE id = :id"
                ),
                {"id": profile_id, "rates": '{"input":"0","output":"2","cache_read":"0"}'},
            )
            # A valid custom-priced request can exceed the former storage cap.
            # Check every monetary column that terminal accounting may write.
            from app.db.base import Base

            monetary = [
                (table.name, column.name)
                for table in Base.metadata.sorted_tables
                for column in table.columns
                if getattr(column.type, "precision", None) == 38
            ]
            for table, column in monetary:
                precision = db.scalar(
                    text(
                        "SELECT numeric_precision FROM information_schema.columns "
                        "WHERE table_name = :table AND column_name = :column AND table_schema = 'public'"
                    ),
                    {"table": table, "column": column},
                )
                assert precision == 38, (table, column)
            db.execute(
                text("UPDATE organizations SET monthly_budget_usd = 1000000 WHERE id = :id"),
                {"id": org_id},
            )
            assert db.scalar(
                text("SELECT monthly_budget_usd FROM organizations WHERE id = :id"), {"id": org_id}
            ) == Decimal("1000000")
            db.execute(
                text("UPDATE organizations SET monthly_budget_usd = NULL WHERE id = :id"),
                {"id": org_id},
            )
        result = _alembic("downgrade", "0374_case_from_conversation")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT numeric_precision FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'workflow_retained_spend' "
                        "AND column_name = 'cost_usd'"
                    )
                )
                == 13
            )
            assert (
                db.scalar(
                    text("SELECT model FROM model_profiles WHERE id = :id"), {"id": profile_id}
                )
                == "alias"
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_routine_chat_mode_migration_maps_destinations_without_changing_authority() -> None:
    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0350_run_reporting_credential").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Chat modes",
                    "slug": f"chat-modes-{org_id}",
                    "owner": user_id,
                },
            )
            agent = _historical_agent(
                db, org_id, owner_user_id=user_id, name="Reporter", slug=f"reporter-{uuid4()}"
            )
            target = _historical_conversation(db, organization_id=org_id, user_id=user_id)
            history = _historical_conversation(db, organization_id=org_id, user_id=None)
            db.flush()
            policy = {"id": "retained-source-consent", "scope_hash": "unchanged"}
            for label, answer_to, result_mode in (
                ("primary", "primary", "report"),
                ("conversation", "conversation", "report"),
                ("log", "run_log", "report"),
                ("inbox", "primary", "inbox"),
            ):
                db.execute(
                    text(
                        "INSERT INTO agent_triggers (id, organization_id, agent_id, created_by_user_id, name, prompt, interval_seconds, next_fire_at, is_active, trigger_type, schedule_kind, event_config, answer_to, result_mode, delivery_conversation_id, conversation_id, approved_sources) "
                        "VALUES (:id, :org, :agent, :person, :name, 'Unchanged prompt', 86400, :next_fire, false, 'schedule', 'interval', '{}', :answer, :result, :target, :history, CAST(:policy AS jsonb))"
                    ),
                    {
                        "id": uuid4(),
                        "org": org_id,
                        "agent": agent.id,
                        "person": user_id,
                        "name": label,
                        "next_fire": datetime.now(UTC),
                        "answer": answer_to,
                        "result": result_mode,
                        "target": target.id if answer_to == "conversation" else None,
                        "history": history.id,
                        "policy": json.dumps(policy),
                    },
                )
            db.commit()
            history_id = history.id
        for action, revision in (
            ("upgrade", "head"),
            ("downgrade", "0350_run_reporting_credential"),
            ("upgrade", "head"),
        ):
            result = _alembic(action, revision)
            assert result.returncode == 0, result.stderr
            if action != "upgrade":
                continue
            with engine.connect() as db:
                rows = db.execute(
                    text(
                        "SELECT name, chat_mode, is_active, prompt, approved_sources FROM agent_triggers WHERE organization_id = :org"
                    ),
                    {"org": org_id},
                ).all()
                assert {row.name: row.chat_mode for row in rows} == {
                    "primary": "per_run",
                    "conversation": "per_run",
                    "log": "shared",
                    "inbox": "shared",
                }
                assert all(
                    not row.is_active
                    and row.prompt == "Unchanged prompt"
                    # 0416_routine_access_review.py converts the review itself; the
                    # consent it records is retained.
                    and {key: row.approved_sources[key] for key in policy} == policy
                    for row in rows
                )
                assert (
                    db.execute(
                        text("SELECT origin FROM conversations WHERE id = :id"), {"id": history_id}
                    ).scalar_one()
                    == "routine"
                )
    finally:
        engine.dispose()


def test_routine_archive_migration_dates_existing_pauses_and_tracks_new_ones() -> None:

    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0417_member_setup").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Archive", "slug": f"archive-{org_id}", "owner": user_id},
            )
            agent = _historical_agent(
                db, org_id, owner_user_id=user_id, name="Reporter", slug=f"reporter-{uuid4()}"
            )
            for name, active in (("running", True), ("paused", False)):
                db.execute(
                    text(
                        "INSERT INTO agent_triggers (id, organization_id, agent_id, created_by_user_id, name, prompt, interval_seconds, next_fire_at, is_active, trigger_type, schedule_kind, event_config) "
                        "VALUES (:id, :org, :agent, :person, :name, 'p', 86400, now(), :active, 'schedule', 'interval', '{}')"
                    ),
                    {
                        "id": uuid4(),
                        "org": org_id,
                        "agent": agent.id,
                        "person": user_id,
                        "name": name,
                        "active": active,
                    },
                )
            db.commit()
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            paused = dict(
                db.execute(
                    text("SELECT name, paused_at FROM agent_triggers WHERE organization_id = :org"),
                    {"org": org_id},
                ).all()
            )
            assert paused["running"] is None and paused["paused"] is not None
            db.execute(
                text(
                    "UPDATE agent_triggers SET is_active = NOT is_active WHERE organization_id = :org"
                ),
                {"org": org_id},
            )
            flipped = dict(
                db.execute(
                    text("SELECT name, paused_at FROM agent_triggers WHERE organization_id = :org"),
                    {"org": org_id},
                ).all()
            )
            assert flipped["running"] is not None and flipped["paused"] is None
        result = _alembic("downgrade", "0417_member_setup")
        assert result.returncode == 0, result.stderr
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()
        # Back to head whatever happened: the next test on this worker expects it.
        _alembic("upgrade", "head")


def test_last_use_migration_copies_history_and_dates_the_rest_from_the_deploy() -> None:
    from app.db.models.agent_run import AgentRun

    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0518_routine_archive").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Usage", "slug": f"usage-{org_id}", "owner": user_id},
            )
            used, idle = (
                _historical_agent(
                    db, org_id, owner_user_id=user_id, name=name, slug=f"{name}-{uuid4()}"
                )
                for name in ("used", "idle")
            )
            # A Core insert names only these columns, so a column a later
            # revision adds to the model is not sent to this older schema.
            for surface, is_test, days in (("web", False, 3), ("web", True, 1), ("eval", False, 1)):
                db.execute(
                    AgentRun.__table__.insert().values(
                        organization_id=org_id,
                        agent_id=used.id,
                        user_id=user_id,
                        surface=surface,
                        is_test=is_test,
                        status="completed",
                        model_label="m",
                        started_at=datetime.now(UTC) - timedelta(days=days),
                    )
                )
            db.commit()
            used_id, idle_id = used.id, idle.id
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            rows = {
                row.resource_id: row
                for row in db.execute(
                    text(
                        "SELECT resource_id, last_used_at, last_used_by_user_id, tracked_since "
                        "FROM resource_last_uses WHERE organization_id = :org"
                    ),
                    {"org": org_id},
                )
            }
            marks = dict(
                db.execute(text("SELECT name, aggregated_through FROM usage_aggregations")).all()
            )
            watermark = marks["resource_last_uses"]
            assert marks["resource_last_uses_tracking_started"] == watermark
            assert rows[used_id].last_used_by_user_id == user_id
            assert (watermark - rows[used_id].last_used_at).days == 3, (
                "a test or eval run is not a use"
            )
            assert rows[idle_id].last_used_at is None
            assert abs((rows[idle_id].tracked_since - watermark).total_seconds()) < 60
        assert _alembic("downgrade", "0518_routine_archive").returncode == 0
        assert _alembic("upgrade", "head").returncode == 0
    finally:
        engine.dispose()
        # Back to head whatever happened: the next test on this worker expects it.
        _alembic("upgrade", "head")


def test_watch_run_migration_moves_last_uses_forward_and_only_forward() -> None:
    from app.db.models.agent_run import AgentRun

    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0527_housekeeping_knowledge").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    now = datetime.now(UTC)
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Watch", "slug": f"watch-{org_id}", "owner": user_id},
            )
            watched, later, thinking = (
                _historical_agent(
                    db, org_id, owner_user_id=user_id, name=name, slug=f"{name}-{uuid4()}"
                )
                for name in ("watched", "later", "thinking")
            )
            for agent, last_used in ((watched, None), (later, now - timedelta(days=1))):
                db.execute(
                    text(
                        "INSERT INTO resource_last_uses (organization_id, resource_type, "
                        "resource_id, last_used_at, tracked_since) "
                        "VALUES (:org, 'agent', :agent, :used, :now)"
                    ),
                    {"org": org_id, "agent": agent.id, "used": last_used, "now": now},
                )
            for agent, kind in ((watched, "watch"), (later, "watch"), (thinking, "trigger")):
                db.execute(
                    AgentRun.__table__.insert().values(
                        organization_id=org_id,
                        agent_id=agent.id,
                        user_id=user_id,
                        surface="proactive",
                        is_test=False,
                        status="completed",
                        model_label="m",
                        started_at=now - timedelta(days=5),
                        routine_kind=kind,
                        routine_origin_id=uuid4() if kind == "watch" else None,
                        routine_policy={} if kind == "watch" else None,
                    )
                )
            db.commit()
            ids = {"watched": watched.id, "later": later.id, "thinking": thinking.id}

        def last_used() -> dict[str, datetime | None]:
            with engine.connect() as db:
                rows = dict(
                    db.execute(
                        text(
                            "SELECT resource_id, last_used_at FROM resource_last_uses "
                            "WHERE organization_id = :org AND resource_type = 'agent'"
                        ),
                        {"org": org_id},
                    ).all()
                )
            return {name: rows.get(agent_id) for name, agent_id in ids.items()}

        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert last_used() == {
            "watched": now - timedelta(days=5),
            "later": now - timedelta(days=1),
            "thinking": None,
        }
        assert _alembic("downgrade", "0527_housekeeping_knowledge").returncode == 0
        assert _alembic("upgrade", "head").returncode == 0
        assert last_used()["watched"] == now - timedelta(days=5)
    finally:
        engine.dispose()
        # Back to head whatever happened: the next test on this worker expects it.
        _alembic("upgrade", "head")


def test_knowledge_base_archive_migration_adds_and_drops_the_column() -> None:
    def columns() -> set[str]:
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.connect() as db:
                return set(
                    db.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'knowledge_bases'"
                        )
                    ).scalars()
                )
        finally:
            engine.dispose()

    assert _alembic("upgrade", "head").returncode == 0
    assert "archived_at" in columns()
    assert _alembic("downgrade", "0520_agent_archive_stops").returncode == 0
    assert "archived_at" not in columns()
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert "archived_at" in columns()


def test_housekeeping_migration_dates_archived_agents_and_workflows_from_the_audit() -> None:
    from app.db.models.agent import Agent
    from app.db.models.workflow import Workflow

    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0521_knowledge_base_archive").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    archived_on = datetime(2026, 3, 1, tzinfo=UTC)
    try:
        with engine.begin() as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Tidy", "slug": f"tidy-{org_id}", "owner": user_id},
            )
            audited, unaudited, live, workflow = uuid4(), uuid4(), uuid4(), uuid4()
            for agent_id, status in (
                (audited, "archived"),
                (unaudited, "archived"),
                (live, "published"),
            ):
                db.execute(
                    insert(Agent.__table__).values(
                        id=agent_id,
                        organization_id=org_id,
                        owner_user_id=user_id,
                        name="Agent",
                        slug=f"agent-{agent_id}",
                        status=status,
                    )
                )
            db.execute(
                insert(Workflow.__table__).values(
                    id=workflow,
                    organization_id=org_id,
                    owner_user_id=user_id,
                    name="Flow",
                    slug=f"flow-{workflow}",
                    status="archived",
                    draft_graph={},
                )
            )
            for action, target_type, target in (
                ("agent.archived", "agent", audited),
                ("workflow.archived", "workflow", workflow),
            ):
                db.execute(
                    text(
                        "INSERT INTO app_admin_audit_logs "
                        "(id, organization_id, action, target_type, target_id, entry_hash, created_at) "
                        "VALUES (:id, :org, :action, :type, :target, 'x', :at)"
                    ),
                    {
                        "id": uuid4(),
                        "org": org_id,
                        "action": action,
                        "type": target_type,
                        "target": str(target),
                        "at": archived_on,
                    },
                )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            agents = dict(
                db.execute(
                    text("SELECT id, archived_at FROM agents WHERE organization_id = :org"),
                    {"org": org_id},
                ).all()
            )
            flow = db.scalar(
                text("SELECT archived_at FROM workflows WHERE id = :id"), {"id": workflow}
            )
            settings = db.scalar(
                text("SELECT housekeeping_settings FROM organizations WHERE id = :id"),
                {"id": org_id},
            )
        assert agents[audited] == archived_on
        assert flow == archived_on
        assert agents[unaudited] is not None
        assert agents[unaudited] > archived_on, "without an entry the clock starts at the upgrade"
        assert agents[live] is None
        assert settings is None
        assert _alembic("downgrade", "0521_knowledge_base_archive").returncode == 0
        assert _alembic("upgrade", "head").returncode == 0
    finally:
        engine.dispose()


def test_skill_archive_migration_adds_and_drops_the_column() -> None:
    def columns() -> set[str]:
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.connect() as db:
                return set(
                    db.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'skills'"
                        )
                    ).scalars()
                )
        finally:
            engine.dispose()

    assert _alembic("upgrade", "head").returncode == 0
    assert "archived_at" in columns()
    assert _alembic("downgrade", "0522_housekeeping").returncode == 0
    assert "archived_at" not in columns()
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert "archived_at" in columns()


def test_routine_read_days_cascade_with_their_organization_and_refuse_other_types() -> None:
    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0525_archive_stop_task").returncode == 0
    result = _alembic("upgrade", "0526_housekeeping_routines")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    read_day = text(
        "INSERT INTO housekeeping_read_days (resource_type, resource_id, day, organization_id) "
        "VALUES (:type, :id, CURRENT_DATE, :org)"
    )
    started = text(
        "SELECT aggregated_through FROM usage_aggregations "
        "WHERE name = 'housekeeping_read_days_started'"
    )
    try:
        with engine.begin() as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Reads", "slug": f"reads-{org_id}", "owner": user_id},
            )
            db.execute(read_day, {"type": "routine", "id": uuid4(), "org": org_id})
        with pytest.raises(IntegrityError), engine.begin() as db:
            db.execute(read_day, {"type": "agent", "id": uuid4(), "org": org_id})
        with engine.begin() as db:
            db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": org_id})
            assert db.scalar(text("SELECT count(*) FROM housekeeping_read_days")) == 0
            assert db.scalar(started) is not None
        assert _alembic("downgrade", "0525_archive_stop_task").returncode == 0
        with engine.begin() as db:
            assert db.scalar(started) is None
        assert _alembic("upgrade", "head").returncode == 0
    finally:
        engine.dispose()


def test_knowledge_read_days_are_accepted_and_removed_on_downgrade() -> None:
    assert _alembic("upgrade", "head").returncode == 0
    assert _alembic("downgrade", "0526_housekeeping_routines").returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    read_day = text(
        "INSERT INTO housekeeping_read_days (resource_type, resource_id, day, organization_id) "
        "VALUES (:type, :id, CURRENT_DATE, :org)"
    )
    spend_columns = text(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'ingestion_spend'"
    )
    try:
        with engine.begin() as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Kb", "slug": f"kb-{org_id}", "owner": user_id},
            )
            assert "sync_log_id" not in set(db.execute(spend_columns).scalars())
        with pytest.raises(IntegrityError), engine.begin() as db:
            db.execute(read_day, {"type": "knowledge_base", "id": uuid4(), "org": org_id})
        result = _alembic("upgrade", "0527_housekeeping_knowledge")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            assert "sync_log_id" in set(db.execute(spend_columns).scalars())
            db.execute(read_day, {"type": "knowledge_base", "id": uuid4(), "org": org_id})
            db.execute(read_day, {"type": "routine", "id": uuid4(), "org": org_id})
        result = _alembic("downgrade", "0526_housekeeping_routines")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            types = db.execute(text("SELECT resource_type FROM housekeeping_read_days"))
            assert list(types.scalars()) == ["routine"]
            db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": org_id})
        assert _alembic("upgrade", "head").returncode == 0
    finally:
        engine.dispose()


def test_currency_settings_upgrade_keeps_existing_prices_and_limits_in_usd() -> None:
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0376_monetary_cost_capacity")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as db:
            user_id, org_id, profile_id = uuid4(), uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.test"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": org_id,
                    "name": "Currency upgrade",
                    "slug": f"currency-{org_id}",
                    "owner": user_id,
                },
            )
            db.execute(
                text("UPDATE organizations SET monthly_budget_usd = 100 WHERE id = :id"),
                {"id": org_id},
            )
            db.execute(
                text(
                    "INSERT INTO model_profiles (id, organization_id, label, provider, model, custom_pricing) VALUES (:id, :org, 'Legacy', 'ollama', 'alias', '{\"input\":\"2\",\"output\":\"3\"}'::jsonb)"
                ),
                {"id": profile_id, "org": org_id},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            row = db.execute(
                text("SELECT currency, monthly_budget_usd FROM organizations WHERE id = :id"),
                {"id": org_id},
            ).one()
            assert row == (None, Decimal(100))
            assert db.scalar(
                text("SELECT custom_pricing FROM model_profiles WHERE id = :id"), {"id": profile_id}
            ) == {"input": "2", "output": "3"}
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            db.execute(
                text(
                    "UPDATE model_profiles SET custom_pricing = custom_pricing || "
                    """'{"currency":"EUR"}'::jsonb WHERE id = :id"""
                ),
                {"id": profile_id},
            )
        result = _alembic("downgrade", "0376_monetary_cost_capacity")
        assert result.returncode != 0
        assert "explicitly reprice them in USD before downgrading" in result.stderr
        with engine.begin() as db:
            assert (
                db.scalar(
                    text("SELECT custom_pricing->>'currency' FROM model_profiles WHERE id = :id"),
                    {"id": profile_id},
                )
                == "EUR"
            )
            db.execute(
                text(
                    "UPDATE model_profiles SET custom_pricing = custom_pricing || "
                    """'{"currency":"USD"}'::jsonb WHERE id = :id"""
                ),
                {"id": profile_id},
            )
        result = _alembic("downgrade", "0376_monetary_cost_capacity")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            assert db.scalar(
                text("SELECT custom_pricing FROM model_profiles WHERE id = :id"), {"id": profile_id}
            ) == {"input": "2", "output": "3"}
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


class TestCaseFromConversationBackfill:
    def test_a_case_from_a_chat_is_flagged_even_once_its_links_are_gone(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        up = _alembic("upgrade", "0373_project_filesystem_mounts")
        assert up.returncode == 0, up.stderr
        rows: dict[str, tuple[str, str | None]] = {
            "copied": ("conversation", None),
            "drafted from a deleted chat": ("synthetic", "asked_by_user_id"),
            "noted from a deleted chat": ("synthetic", "noted_by_user_id"),
            "with a person's turn": ("synthetic", "history_author_ids"),
            "drafted from a run": ("synthetic", "source_run_id"),
            "drafted from a document": ("synthetic", "source_document_id"),
            "typed": ("manual", None),
            "imported": ("import", None),
            "uncertain old revision": ("synthetic", None),
            "uncertain current revision": ("synthetic", None),
            "document reference already deleted": ("synthetic", None),
            "document and chat": ("synthetic", "source_run_id"),
            "document and note": ("synthetic", "noted_by_user_id"),
            "document and history": ("synthetic", "history_author_ids"),
        }
        ids = {name: uuid4() for name in rows}
        dataset, organization, uncertain_case = uuid4(), uuid4(), uuid4()
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                for position, (name, (source, link)) in enumerate(rows.items()):
                    connection.execute(
                        text(
                            "INSERT INTO dataset_cases (id, dataset_id, organization_id, case_id, "
                            "input, source, position, added_in, removed_in, improvement_partition, "
                            "asked_by_user_id, noted_by_user_id, source_run_id, "
                            "source_document_id, history, history_author_ids) VALUES (:id, "
                            ":dataset, :org, :case, 'Q', :source, :position, :added, :removed, 'train', "
                            ":asked_by_user_id, :noted_by_user_id, :source_run_id, "
                            ":source_document_id, CAST(:history AS jsonb), "
                            "CAST(:authors AS uuid[]))"
                        ),
                        {
                            "id": ids[name],
                            "dataset": dataset,
                            "org": organization,
                            "case": uncertain_case if name.startswith("uncertain") else uuid4(),
                            "added": 2 if name == "uncertain current revision" else 1,
                            "removed": 2 if name == "uncertain old revision" else None,
                            "source": source,
                            "position": position,
                            **{
                                column: uuid4()
                                if column == link
                                or (
                                    name.startswith("document and ")
                                    and column == "source_document_id"
                                )
                                else None
                                for column in (
                                    "asked_by_user_id",
                                    "noted_by_user_id",
                                    "source_run_id",
                                    "source_document_id",
                                )
                            },
                            "history": '[{"role": "user", "content": "Hi"}]'
                            if link == "history_author_ids"
                            else "[]",
                            "authors": [str(uuid4())] if link == "history_author_ids" else [],
                        },
                    )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            with engine.connect() as connection:
                flags = dict(
                    connection.execute(
                        text("SELECT id, from_conversation FROM dataset_cases")
                    ).all()
                )
            assert {name: flags[ids[name]] for name in rows} == {
                "copied": True,
                "drafted from a deleted chat": True,
                "noted from a deleted chat": True,
                "with a person's turn": True,
                "drafted from a run": True,
                "drafted from a document": False,
                "typed": False,
                "imported": False,
                "uncertain old revision": True,
                "uncertain current revision": True,
                "document reference already deleted": True,
                "document and chat": True,
                "document and note": True,
                "document and history": True,
            }
            check = _alembic("check")
            assert check.returncode == 0, check.stderr
            down = _alembic("downgrade", "0373_project_filesystem_mounts")
            assert down.returncode == 0, down.stderr
            with engine.connect() as connection:
                assert not connection.execute(
                    text(
                        "SELECT 1 FROM information_schema.columns WHERE "
                        "table_name='dataset_cases' AND column_name='from_conversation'"
                    )
                ).first()
                assert connection.scalar(text("SELECT count(*) FROM dataset_cases")) == len(rows)
        finally:
            engine.dispose()


def test_event_source_downgrade_preserves_runnable_fire_jobs() -> None:
    from app.db.models.background_job import BackgroundJob

    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    legacy = {"trigger_id": str(uuid4()), "event_context": "already rendered"}
    nullable = {**legacy, "event_source_id": None}
    try:
        with engine.begin() as connection:
            connection.execute(
                insert(BackgroundJob),
                [
                    {
                        "kind": "fire-trigger",
                        "pool": "agent",
                        "max_attempts": 3,
                        "status": status,
                        "payload": nullable,
                    }
                    for status in ("queued", "running", "dead")
                ],
            )
            source_job = connection.scalar(
                insert(BackgroundJob)
                .values(
                    kind="fire-trigger",
                    pool="agent",
                    max_attempts=3,
                    status="queued",
                    payload={**legacy, "event_source_id": str(uuid4())},
                )
                .returning(BackgroundJob.id)
            )
        for status in ("queued", "dead"):
            with engine.begin() as connection:
                connection.execute(
                    update(BackgroundJob)
                    .where(BackgroundJob.id == source_job)
                    .values(status=status)
                )
            refused = _alembic("downgrade", "0364_merge_routine_and_kb")
            assert refused.returncode != 0 and "source-bound fire-trigger jobs" in refused.stderr
        with engine.begin() as connection:
            connection.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == source_job)
                .values(status="cancelled")
            )
        result = _alembic("downgrade", "0364_merge_routine_and_kb")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert connection.scalars(
                select(BackgroundJob.payload).where(
                    BackgroundJob.payload["trigger_id"].astext == legacy["trigger_id"],
                    BackgroundJob.status != "cancelled",
                )
            ).all() == [legacy, legacy, legacy]
    finally:
        with engine.begin() as connection:
            connection.execute(
                delete(BackgroundJob).where(
                    BackgroundJob.payload["trigger_id"].astext == legacy["trigger_id"]
                )
            )
        engine.dispose()
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr


def test_event_source_downgrade_retires_only_obsolete_queue_work() -> None:
    from app.db.models.background_job import BackgroundJob
    from app.db.models.background_schedule import BackgroundSchedule
    from app.db.models.background_task_kind import BackgroundTaskKind
    from app.db.models.event_source import (
        EventDelivery,
        EventDispatch,
        EventSource,
        EventSourceCredential,
    )
    from app.db.models.organization import Organization

    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    owner, org, credential, source, receipt, dispatch, job, sweep = (uuid4() for _ in range(8))
    retention = "source-delivery-retention"
    try:
        with engine.begin() as conn:
            conn.execute(_HISTORICAL_USER_INSERT, {"id": owner, "email": f"{owner}@example.com"})
            conn.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org, "slug": str(org), "name": "Test", "owner": owner},
            )
            conn.execute(
                insert(EventSourceCredential).values(
                    id=credential, organization_id=org, sealed_secret="sealed", secret_key_version=1
                )
            )
            conn.execute(
                insert(EventSource).values(
                    id=source,
                    organization_id=org,
                    secret_id=credential,
                    name="Events",
                    provider="webhook",
                    auth={},
                )
            )
            conn.execute(
                insert(EventDelivery).values(
                    id=receipt,
                    organization_id=org,
                    source_id=source,
                    body={"event": "still needed"},
                )
            )
            conn.execute(
                insert(EventDispatch).values(
                    id=dispatch, organization_id=org, delivery_id=receipt, status="pending"
                )
            )
            conn.execute(
                insert(BackgroundJob).values(
                    id=job,
                    kind="dispatch-source-event",
                    pool="system",
                    max_attempts=3,
                    payload={"dispatch_id": str(dispatch), "organization_id": str(org)},
                )
            )
            conn.execute(
                insert(BackgroundJob).values(
                    id=sweep, kind=retention, pool="system", max_attempts=1, status="running"
                )
            )
            conn.execute(
                insert(BackgroundSchedule).values(
                    name=retention,
                    kind=retention,
                    interval_seconds=86400,
                    next_run_at=datetime.now(UTC),
                )
            )
            conn.execute(insert(BackgroundTaskKind).values(kind=retention))
        blocked = _alembic("downgrade", "0364_merge_routine_and_kb")
        assert blocked.returncode != 0 and "settle pending source work" in blocked.stderr
        with engine.begin() as conn:
            # A refused downgrade must leave the accepted input and job intact.
            assert conn.scalar(select(EventDelivery.body).where(EventDelivery.id == receipt)) == {
                "event": "still needed"
            }
            assert (
                conn.scalar(select(BackgroundJob.status).where(BackgroundJob.id == job)) == "queued"
            )
            conn.execute(
                update(EventDispatch)
                .where(EventDispatch.id == dispatch)
                .values(status="skipped", completed_at=datetime.now(UTC))
            )
        blocked = _alembic("downgrade", "0364_merge_routine_and_kb")
        assert blocked.returncode != 0 and "running event source jobs" in blocked.stderr
        with engine.begin() as conn:
            conn.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == sweep)
                .values(status="dead", last_error="original failure")
            )
        result = _alembic("downgrade", "0364_merge_routine_and_kb")
        assert result.returncode == 0, result.stderr
        with DatabaseSession(engine) as db:
            for retired in (job, sweep):
                row = db.get(BackgroundJob, retired)
                assert row is not None and row.status == "cancelled"
                assert row.finished_at is not None and row.settled_at is not None
            assert db.get(BackgroundJob, sweep).last_error == "original failure"
            assert db.get(BackgroundSchedule, retention) is None
            assert (
                db.scalar(select(BackgroundTaskKind.id).where(BackgroundTaskKind.kind == retention))
                is None
            )
    finally:
        with engine.begin() as conn:
            conn.execute(delete(BackgroundJob).where(BackgroundJob.id.in_((job, sweep))))
            conn.execute(delete(BackgroundSchedule).where(BackgroundSchedule.name == retention))
            conn.execute(delete(BackgroundTaskKind).where(BackgroundTaskKind.kind == retention))
            conn.execute(delete(Organization).where(Organization.id == org))
            conn.execute(delete(User).where(User.id == owner))
        engine.dispose()
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr


def test_routine_access_review_converts_each_routine_and_its_parked_run_and_back() -> None:
    """0416_routine_access_review.py: legacy consents never grant unverifiable authority."""
    from app.schemas.routine_sources import RoutineSourcePolicy

    previous = "0415_app_tasks"
    assert _alembic("upgrade", "head").returncode == 0
    result = _alembic("downgrade", previous)
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    version = str(uuid4())

    def legacy(mode: str) -> dict[str, object]:
        policy: dict[str, object] = {
            "mode": mode,
            "id": str(uuid4()),
            "consented_by": str(uuid4()),
            "reviewed_at": datetime.now(UTC).isoformat(),
            "version_id": version,
            "scope_hash": "a" * 64,
            "spec_hash": "b" * 64,
            "behavior": {"capability:sandbox": "c" * 64} if mode == "follow_agent" else None,
        }
        if mode == "follow_agent":
            policy["approved_ceiling"] = dict(policy)
        return policy

    def consent(tool: str, bound: str) -> dict[str, object]:
        return {
            "capability_id": "sandbox",
            "tool_id": tool,
            "id": str(uuid4()),
            "consented_by": str(uuid4()),
            "version_id": bound,
            "intent_hash": "e" * 64,
        }

    OFF = {"capability_id": "sandbox", "tool_id": "execute", "setting": "off"}
    rows = {
        "agent": (legacy("restricted"), "agent", [], []),
        "follow": (
            legacy("follow_agent"),
            None,
            [],
            [{"capability_id": "sandbox", "tool_id": "execute", "setting": "off"}],
        ),
        "per_tool": (
            legacy("restricted"),
            "per_tool",
            [consent("execute", version), consent("write_file", str(uuid4()))],
            [],
        ),
        "manual": (legacy("restricted"), "manual", [consent("execute", version)], []),
        "pending": (
            {"pending_review": True, "mode": "follow_agent", "unavailable_sources": ["Notion"]},
            None,
            [],
            [OFF],
        ),
        # A departed creator's routine: no review, but its narrowing.
        "removed": (None, None, [], [OFF]),
        # The previous version refused to read these settings.
        "unreadable": (legacy("restricted"), "agent", [], [OFF, "execute"]),
    }
    try:
        with DatabaseSession(engine, expire_on_commit=False) as db:
            user_id, org_id = uuid4(), uuid4()
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org_id, "name": "Access", "slug": f"access-{org_id}", "owner": user_id},
            )
            agent_id = _historical_agent(
                db, org_id, owner_user_id=user_id, name="Worker", slug=f"worker-{uuid4()}"
            ).id
            for label, (policy, action_mode, consents, settings) in rows.items():
                db.execute(
                    text(
                        "INSERT INTO agent_triggers (id, organization_id, agent_id, created_by_user_id, name, prompt, interval_seconds, next_fire_at, is_active, trigger_type, schedule_kind, event_config, approved_sources, action_mode, action_consents, tool_settings) "
                        "VALUES (:id, :org, :agent, :person, :name, 'Unchanged prompt', 86400, :next_fire, true, 'schedule', 'interval', '{}', CAST(:policy AS jsonb), :action_mode, CAST(:consents AS jsonb), CAST(:settings AS jsonb))"
                    ),
                    {
                        "id": uuid4(),
                        "org": org_id,
                        "agent": agent_id,
                        "person": user_id,
                        "name": label,
                        "next_fire": datetime.now(UTC),
                        "policy": json.dumps(policy),
                        "action_mode": action_mode,
                        "consents": json.dumps(consents),
                        "settings": json.dumps(settings),
                    },
                )
            parked, answering = uuid4(), uuid4()
            for run_id, status, policy in (
                (
                    parked,
                    "awaiting_approval",
                    {
                        "acts_as_creator": True,
                        "approved_sources": legacy("restricted"),
                        "action_mode": "per_tool",
                        "action_consents": [consent("execute", version)],
                        "tool_settings": [],
                    },
                ),
                (
                    answering,
                    "awaiting_answer",
                    {
                        "acts_as_creator": True,
                        "approved_sources": legacy("follow_agent"),
                        "action_mode": None,
                        "action_consents": [],
                        "tool_settings": [OFF],
                    },
                ),
            ):
                db.execute(
                    text(
                        "INSERT INTO agent_runs (id, organization_id, agent_id, surface, status, "
                        "input_tokens, output_tokens, cost_usd, cost_is_partial, routine_kind, routine_policy) "
                        "VALUES (:id, :org, :agent, 'schedule', :status, 0, 0, 0, false, "
                        "'trigger', CAST(:policy AS jsonb))"
                    ),
                    {
                        "id": run_id,
                        "org": org_id,
                        "agent": agent_id,
                        "status": status,
                        "policy": json.dumps(policy),
                    },
                )
            db.commit()

        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            stored, active = {}, {}
            for row in db.execute(
                text(
                    "SELECT name, approved_sources, is_active FROM agent_triggers "
                    "WHERE organization_id = :org"
                ),
                {"org": org_id},
            ):
                stored[row.name], active[row.name] = row.approved_sources, row.is_active
            snapshot, answering_snapshot = (
                db.execute(
                    text("SELECT routine_policy FROM agent_runs WHERE id = :id"), {"id": run_id}
                ).scalar_one()
                for run_id in (parked, answering)
            )
            trust = db.execute(
                text("SELECT routines_may_trust_agent FROM organizations WHERE id = :id"),
                {"id": org_id},
            ).scalar_one()
        assert trust is False
        # Waiting for review keeps the Off a later review must show, and does not fire.
        assert stored["pending"] == {
            "pending_review": True,
            "unavailable_sources": ["Notion"],
            "tools": [OFF],
        }
        assert stored["removed"] == {
            "pending_review": True,
            "unavailable_sources": [],
            "tools": [OFF],
        }
        assert stored["unreadable"] == stored["removed"]
        waiting = ("pending", "removed", "unreadable")
        assert {name: active[name] for name in waiting} == dict.fromkeys(waiting, False)
        assert active["agent"] is True
        reviews = {
            name: RoutineSourcePolicy.model_validate(value)
            for name, value in stored.items()
            if name not in waiting
        }
        assert {name: review.mode for name, review in reviews.items()} == dict.fromkeys(
            reviews, "reviewed"
        )
        assert {name: review.grandfathered for name, review in reviews.items()} == {
            "agent": True,
            "follow": True,
            "per_tool": False,
            "manual": False,
        }
        assert {name: review.delegates for name, review in reviews.items()} == {
            "agent": "allow",
            "follow": "allow",
            "per_tool": "ask",
            "manual": "ask",
        }
        assert {
            name: sorted((tool.tool_id, tool.setting) for tool in review.tools)
            for name, review in reviews.items()
        } == {
            "agent": [],
            "follow": [("execute", "off")],
            "per_tool": [("execute", "ask")],
            "manual": [],
        }
        assert reviews["follow"].approved_ceiling is not None
        assert "action_mode" not in snapshot and "action_consents" not in snapshot
        parked_review = RoutineSourcePolicy.model_validate(snapshot["approved_sources"])
        assert [(tool.tool_id, tool.setting) for tool in parked_review.tools] == [
            ("execute", "ask")
        ]
        answering_review = RoutineSourcePolicy.model_validate(
            answering_snapshot["approved_sources"]
        )
        assert answering_review.grandfathered is True
        assert [(tool.tool_id, tool.setting) for tool in answering_review.tools] == [
            ("execute", "off")
        ]

        result = _alembic("downgrade", previous)
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            restored = {
                row.name: (row.approved_sources["mode"], row.action_mode, row.action_consents)
                for row in db.execute(
                    text(
                        "SELECT name, approved_sources, action_mode, action_consents FROM agent_triggers WHERE organization_id = :org"
                    ),
                    {"org": org_id},
                )
            }
        with engine.connect() as db:
            restored_settings = {
                row.name: row.tool_settings
                for row in db.execute(
                    text(
                        "SELECT name, tool_settings FROM agent_triggers "
                        "WHERE organization_id = :org AND name IN ('follow', 'pending')"
                    ),
                    {"org": org_id},
                )
            }
        assert restored_settings == {"follow": [OFF], "pending": [OFF]}
        # Grandfathered reviews run as the agent allows again; every other allow is lost.
        assert restored == {
            "agent": ("restricted", "agent", []),
            "follow": ("follow_agent", "agent", []),
            "per_tool": ("restricted", "per_tool", []),
            "manual": ("restricted", "per_tool", []),
            # Once approved on the previous version, it asks before what changes something.
            "pending": ("restricted", "per_tool", []),
            "removed": ("restricted", "per_tool", []),
            "unreadable": ("restricted", "per_tool", []),
        }
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


class TestServiceConnectionsRename:
    @staticmethod
    def _kb_endpoint(engine, kb_id):
        with engine.connect() as connection:
            return connection.scalar(
                text("SELECT embedding_endpoint_id FROM knowledge_bases WHERE id = :id"),
                {"id": kb_id},
            )

    def test_rows_survive_and_the_knowledge_base_foreign_key_follows_the_table(self):
        reset = _alembic("downgrade", "base")
        assert reset.returncode == 0, reset.stderr
        up = _alembic("upgrade", "0364_merge_routine_and_kb")
        assert up.returncode == 0, up.stderr
        engine = create_engine(_url(MIGRATION_DATABASE))
        service_id, kb_id = uuid4(), uuid4()
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(
                        "INSERT INTO local_services (id, kind, provider, name, base_url, is_active) "
                        "VALUES (:id, 'embedding', 'ollama', 'gpu', 'http://ollama:11434/v1', true)"
                    ),
                    {"id": service_id},
                )
                connection.execute(
                    text(
                        "INSERT INTO knowledge_bases (id, name, scope, collection_name, "
                        "embedding_model, embedding_dim, embedding_provider, "
                        "embedding_endpoint_id, is_default, visibility) VALUES (:kb, 'Docs', 'app', "
                        "'docs_c', 'nomic-embed-text', 768, 'ollama', :id, false, 'org')"
                    ),
                    {"kb": kb_id, "id": service_id},
                )
            up = _alembic("upgrade", "head")
            assert up.returncode == 0, up.stderr
            inspector = inspect(engine)
            assert inspector.has_table("service_connections")
            assert not inspector.has_table("local_services")
            with engine.connect() as connection:
                row = connection.execute(
                    text("SELECT requires_key, secret_id, base_url FROM service_connections")
                ).one()
            assert tuple(row) == (False, None, "http://ollama:11434/v1")
            checks = {c["name"] for c in inspector.get_check_constraints("service_connections")}
            assert checks == {
                "service_connections_ck_service_connections_kind_check",
                "service_connections_ck_service_connections_deployment_k_44ad",
                "service_connections_price_embedding_check",
                "service_connections_vision_model_check",
            }
            fk = next(
                f
                for f in inspector.get_foreign_keys("knowledge_bases")
                if f["constrained_columns"] == ["embedding_endpoint_id"]
            )
            assert fk["referred_table"] == "service_connections"
            assert fk["name"] == "knowledge_bases_embedding_endpoint_id_fkey"
            assert self._kb_endpoint(engine, kb_id) == service_id
            assert inspector.get_pk_constraint("service_connections")["name"] == (
                "service_connections_pkey"
            )
            assert {f["name"] for f in inspector.get_foreign_keys("service_connections")} == {
                "service_connections_created_by_user_id_fkey",
                "service_connections_organization_id_fkey",
                "service_connections_secret_id_fkey",
            }
            assert {i["name"] for i in inspector.get_indexes("service_connections")} == {
                "service_connections_organization_id_idx",
                "service_connections_secret_id_idx",
            }
            assert _alembic("check").returncode == 0
            down = _alembic("downgrade", "0364_merge_routine_and_kb")
            assert down.returncode == 0, down.stderr
            inspector = inspect(engine)
            assert inspector.has_table("local_services")
            assert not inspector.has_table("service_connections")
            columns = {c["name"] for c in inspector.get_columns("local_services")}
            assert "secret_id" not in columns and "requires_key" not in columns
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT count(*) FROM local_services")) == 1
            assert self._kb_endpoint(engine, kb_id) == service_id
            again = _alembic("upgrade", "head")
            assert again.returncode == 0, again.stderr
        finally:
            engine.dispose()


def test_embedding_receipt_precision_downgrade_refuses_financial_data_loss() -> None:
    """0367 preserves sub-microdollar receipts and never silently rounds on downgrade."""
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    receipt_id = uuid4()
    from decimal import Decimal

    try:
        with engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO ingestion_spend (id, model, input_tokens, output_tokens, cost_usd, cost_is_partial) VALUES (:id, 'text-embedding-3-small', 8, 0, 0.00000016, false)"
                ),
                {"id": receipt_id},
            )
        refused = _alembic("downgrade", "0366_docling_parser")
        assert refused.returncode != 0
        assert "sub-microdollar receipts would lose financial data" in refused.stderr
        with engine.begin() as db:
            value = db.scalar(
                text("SELECT cost_usd FROM ingestion_spend WHERE id=:id"), {"id": receipt_id}
            )
            assert value == Decimal("0.00000016")
            db.execute(text("DELETE FROM ingestion_spend WHERE id=:id"), {"id": receipt_id})
        result = _alembic("downgrade", "0366_docling_parser")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT numeric_scale FROM information_schema.columns WHERE table_name='ingestion_spend' AND column_name='cost_usd'"
                    )
                )
                == 6
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT numeric_scale FROM information_schema.columns WHERE table_name='ingestion_spend' AND column_name='cost_usd'"
                    )
                )
                == 12
            )
    finally:
        engine.dispose()


def test_croniter7_preserves_schedule_owners_and_rolls_back_unrepresentable_rows() -> None:
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import column as sql_column
    from sqlalchemy import table as sql_table
    from sqlalchemy.dialects.postgresql import JSONB

    path = Path(__file__).parents[1] / "alembic/versions/0376_croniter7_schedules.py"
    spec = importlib.util.spec_from_file_location("cron7_pg", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(_url(MIGRATION_DATABASE))
    schema = f"cron_test_{uuid4().hex}"
    owners = (
        ("agent_triggers", "cron_expression"),
        ("workflow_exposures", "cron_expression"),
        ("eval_suites", "schedule_cron"),
    )
    graphs = (
        ("workflows", "draft_graph"),
        ("workflow_versions", "graph"),
        ("workflow_runs", "draft_graph_snapshot"),
    )
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            for table, column in owners:
                connection.execute(
                    text(
                        f"CREATE TABLE {table} (id text PRIMARY KEY, {column} text, next_fire_at timestamptz)"
                    )
                )
                connection.execute(
                    sql_table(
                        table, sql_column("id"), sql_column(column), sql_column("next_fire_at")
                    )
                    .insert()
                    .values(
                        id="old",
                        **{
                            column: "* * * * 6/1",
                            "next_fire_at": datetime(2026, 11, 16, 12, 1, tzinfo=UTC),
                        },
                    )
                )
            graph = {
                "nodes": [
                    {
                        "definition_id": "trigger.schedule",
                        "config": {
                            "cron_expression": "59/15 * * * *",
                            "input": {"literal": "59/15 * * * *"},
                        },
                    },
                    {
                        "definition_id": "transform.map",
                        "config": {"cron_expression": "59/15 * * * *"},
                    },
                    {
                        "definition_id": "trigger.schedule",
                        "config": {"cron_expression": "0 23/6 * * *"},
                    },
                ],
                "note": "unchanged",
            }
            for table, column in graphs:
                connection.execute(
                    text(f"CREATE TABLE {table} (id text PRIMARY KEY, {column} jsonb)")
                )
                connection.execute(
                    sql_table(table, sql_column("id"), sql_column(column, JSONB))
                    .insert()
                    .values(id="old", **{column: graph}),
                )
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                for table, column in owners:
                    assert connection.execute(
                        select(sql_table(table, sql_column(column), sql_column("next_fire_at")))
                    ).one() == ("* * * * */1", datetime(2026, 11, 16, 12, 1, tzinfo=UTC))
                expected = json.loads(json.dumps(graph))
                expected["nodes"][0]["config"]["cron_expression"] = "*/15 * * * *"
                expected["nodes"][2]["config"]["cron_expression"] = "0 */6 * * *"
                for table, column in graphs:
                    assert (
                        connection.scalar(select(sql_table(table, sql_column(column, JSONB))))
                        == expected
                    )
                connection.execute(
                    text("UPDATE agent_triggers SET cron_expression='59/15 * * * *'")
                )
                migration.downgrade()
                assert (
                    connection.scalar(text("SELECT cron_expression FROM agent_triggers"))
                    == "59 * * * *"
                )
                connection.execute(
                    text("UPDATE agent_triggers SET cron_expression='59/15 * * * *'")
                )
                connection.execute(text("UPDATE eval_suites SET schedule_cron='0 0 31 2 *'"))
                with (
                    pytest.raises(ValueError, match="eval_suites row old"),
                    connection.begin_nested(),
                ):
                    migration.upgrade()
                assert (
                    connection.scalar(text("SELECT cron_expression FROM agent_triggers"))
                    == "59/15 * * * *"
                )
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()


def test_code_mode_calls_upgrade_from_the_released_history_and_downgrade_without_replaying_it() -> (
    None
):
    released = "0375_merge_service_connections"
    # Other migration tests leave independent branch heads applied. Upgrading
    # to an ancestor does not remove those branches or their script column.
    reset = _alembic("downgrade", "base")
    assert reset.returncode == 0, reset.stderr
    assert _alembic("upgrade", released).returncode == 0
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as connection:
            assert "script_calls" not in {
                col["name"] for col in inspect(connection).get_columns("tool_calls")
            }
            assert "holdout_share" in {
                col["name"] for col in inspect(connection).get_columns("improvement_runs")
            }
        upgraded = _alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.connect() as connection:
            assert "script_calls" in {
                col["name"] for col in inspect(connection).get_columns("tool_calls")
            }
            constraints = connection.scalars(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = 'intercepted_tool_calls'::regclass AND contype = 'c'"
                )
            ).all()
            assert any(isinstance(value, str) and "external" in value for value in constraints)
            assert (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
            )
        for target in (
            released,
            "0367_tool_call_script_calls@-1",
            "0365_intercepted_call_external@-1",
            "0375_tool_approval_platform_call@-1",
        ):
            down = _alembic("downgrade", target)
            assert down.returncode == 0, down.stderr
        with engine.connect() as connection:
            assert "script_calls" not in {
                col["name"] for col in inspect(connection).get_columns("tool_calls")
            }
            assert "holdout_share" in {
                col["name"] for col in inspect(connection).get_columns("improvement_runs")
            }
            # A targeted downgrade preserves independent provider branches, which
            # can leave several rows in alembic_version.
            applied = set(connection.scalars(text("SELECT version_num FROM alembic_version")))
            assert released in applied
        upgraded_again = _alembic("upgrade", "head")
        assert upgraded_again.returncode == 0, upgraded_again.stderr
    finally:
        engine.dispose()


def test_desktop_install_snooze_round_trip_preserves_accounts_and_matches_models() -> None:
    reset = _alembic("downgrade", "base")
    assert reset.returncode == 0, reset.stderr
    previous = "0387_private_browser_profiles"
    result = _alembic("upgrade", previous)
    assert result.returncode == 0, result.stderr
    actor = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            connection.execute(
                _HISTORICAL_USER_INSERT, {"id": actor, "email": f"{actor}@example.com"}
            )
        result = _alembic("upgrade", "0388_desktop_install_snooze")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            columns = {
                column["name"]: column for column in inspect(connection).get_columns("users")
            }
            assert columns["desktop_install_snoozed_until"]["nullable"]
            assert columns["desktop_install_snoozed_until"]["type"].timezone
            assert (
                connection.scalar(
                    text("SELECT desktop_install_snoozed_until FROM users WHERE id=:id"),
                    {"id": actor},
                )
                is None
            )
            connection.execute(
                text("UPDATE users SET desktop_install_snoozed_until=:until WHERE id=:id"),
                {"id": actor, "until": datetime.now(UTC) + timedelta(days=14)},
            )
        result = _alembic("downgrade", previous)
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert "desktop_install_snoozed_until" not in {
                column["name"] for column in inspect(connection).get_columns("users")
            }
            assert (
                connection.scalar(text("SELECT count(*) FROM users WHERE id=:id"), {"id": actor})
                == 1
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


def test_event_delivery_history_index_round_trip_preserves_receipts_and_matches_models() -> None:
    from app.db.models.event_source import EventDelivery

    previous = "0389_eval_arm_answer_prices"
    result = _alembic("upgrade", previous)
    assert result.returncode == 0, result.stderr
    actor, organization, secret, source, receipt = (uuid4() for _ in range(5))
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with DatabaseSession(engine) as db:
            db.execute(_HISTORICAL_USER_INSERT, {"id": actor, "email": f"{actor}@example.test"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {
                    "id": organization,
                    "name": "History",
                    "slug": f"history-{organization}",
                    "owner": actor,
                },
            )
            # Raw SQL with the columns these tables had at `previous`: the models
            # carry columns added since, which a database at that revision lacks.
            db.execute(
                text(
                    "INSERT INTO event_source_credentials "
                    "(id, organization_id, sealed_secret, secret_key_version) "
                    "VALUES (:id, :org, 'opaque-test-envelope', 1)"
                ),
                {"id": secret, "org": organization},
            )
            db.execute(
                text(
                    "INSERT INTO event_sources (id, organization_id, owner_user_id, name, "
                    "provider, auth, visibility, is_active, secret_id) VALUES (:id, :org, "
                    ":owner, 'History', 'github', '{}', 'private', true, :secret)"
                ),
                {"id": source, "org": organization, "owner": actor, "secret": secret},
            )
            db.execute(
                text(
                    "INSERT INTO event_deliveries (id, organization_id, source_id, external_id, "
                    "body, headers) VALUES (:id, :org, :source, 'original', "
                    "CAST(:body AS jsonb), CAST(:headers AS jsonb))"
                ),
                {
                    "id": receipt,
                    "org": organization,
                    "source": source,
                    "body": '{"retained": true}',
                    "headers": '{"x-github-event": "issues"}',
                },
            )
            db.commit()
        expected_columns = ["organization_id", "source_id", "created_at", "id"]
        for action, revision, indexed in (
            ("upgrade", "head", True),
            ("downgrade", previous, False),
            ("upgrade", "head", True),
        ):
            result = _alembic(action, revision)
            assert result.returncode == 0, result.stderr
            with engine.connect() as db:
                indexes = {row["name"]: row for row in inspect(db).get_indexes("event_deliveries")}
                assert ("ix_event_delivery_history" in indexes) is indexed
                if indexed:
                    assert indexes["ix_event_delivery_history"]["column_names"] == expected_columns
                row = db.execute(
                    select(
                        EventDelivery.body, EventDelivery.headers, EventDelivery.external_id
                    ).where(EventDelivery.id == receipt)
                ).one()
                assert row == ({"retained": True}, {"x-github-event": "issues"}, "original")
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
        config = Config("alembic.ini")
        heads = ScriptDirectory.from_config(config).get_heads()
        assert len(heads) == 1
        with engine.connect() as db:
            assert (
                db.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == heads
            )
    finally:
        engine.dispose()


def test_routine_payload_fields_keep_legacy_prompts_and_guard_downgrade() -> None:
    previous = "0418_retention_fk_indexes"
    head = "0419_routine_payload_fields"
    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    downgraded = _alembic("downgrade", previous)
    assert downgraded.returncode == 0, downgraded.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    owner, org, agent, routine = uuid4(), uuid4(), uuid4(), uuid4()
    prompt = "Review {{event.action}}"

    def template_flag() -> bool | None:
        with engine.connect() as db:
            return db.scalar(
                text("SELECT event_prompt_template FROM agent_triggers WHERE id = :id"),
                {"id": routine},
            )

    def set_template_flag(value: bool) -> None:
        with engine.begin() as db:
            db.execute(
                text("UPDATE agent_triggers SET event_prompt_template = :value WHERE id = :id"),
                {"id": routine, "value": value},
            )

    try:
        with DatabaseSession(engine) as db:
            db.execute(_HISTORICAL_USER_INSERT, {"id": owner, "email": f"{owner}@example.com"})
            db.execute(
                _HISTORICAL_ORGANIZATION_INSERT,
                {"id": org, "name": "Payload fields", "slug": f"payload-{org}", "owner": owner},
            )
            db.execute(
                text(
                    "INSERT INTO agents (id, organization_id, visibility, slug, name, status) "
                    "VALUES (:id, :org, 'private', :slug, 'Worker', 'draft')"
                ),
                {"id": agent, "org": org, "slug": f"worker-{agent.hex[:8]}"},
            )
            db.execute(
                text(
                    "INSERT INTO agent_triggers"
                    " (id, organization_id, agent_id, created_by_user_id, prompt, trigger_type, is_active, schedule_kind,"
                    " event_source, event_config, event_secret_encrypted, secret_key_version)"
                    " VALUES (:id, :org, :agent, :owner, :prompt, 'event', true, 'interval',"
                    " 'webhook', '{}'::jsonb, 'legacy-envelope', 1)"
                ),
                {"id": routine, "org": org, "agent": agent, "owner": owner, "prompt": prompt},
            )
            db.commit()
        upgraded = _alembic("upgrade", head)
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.connect() as db:
            stored = db.scalar(
                text("SELECT prompt FROM agent_triggers WHERE id = :id"), {"id": routine}
            )
        assert stored == prompt and not template_flag()
        set_template_flag(True)
        blocked = _alembic("downgrade", previous)
        assert blocked.returncode != 0
        assert "Disable every routine's event prompt template" in blocked.stderr
        assert template_flag()
        set_template_flag(False)
        downgraded = _alembic("downgrade", previous)
        assert downgraded.returncode == 0, downgraded.stderr
        with engine.connect() as db:
            stored = db.scalar(
                text("SELECT prompt FROM agent_triggers WHERE id = :id"), {"id": routine}
            )
            assert stored == prompt
        restored = _alembic("upgrade", "head")
        assert restored.returncode == 0, restored.stderr
        drift = _alembic("check")
        assert drift.returncode == 0, drift.stderr
    finally:
        engine.dispose()


def test_totp_migration_preserves_existing_accounts_and_matches_models() -> None:
    previous = "0392_mcp_app_approvals"
    revision = "0394_user_totp"
    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    downgraded = _alembic("downgrade", previous)
    assert downgraded.returncode == 0, downgraded.stderr
    actor = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            connection.execute(
                _HISTORICAL_USER_INSERT, {"id": actor, "email": f"{actor}@example.com"}
            )
        upgraded = _alembic("upgrade", revision)
        assert upgraded.returncode == 0, upgraded.stderr
        with engine.connect() as connection:
            factors = connection.execute(
                text(
                    "SELECT totp_secret, totp_secret_key_version, totp_last_step, totp_recovery_hashes "
                    "FROM users WHERE id=:id"
                ),
                {"id": actor},
            ).one()
            assert tuple(factors) == (None, None, None, None)

        downgraded = _alembic("downgrade", previous)
        assert downgraded.returncode == 0, downgraded.stderr
        with engine.connect() as connection:
            names = {column["name"] for column in inspect(connection).get_columns("users")}
            assert not any(name.startswith("totp_") for name in names)
            assert (
                connection.scalar(text("SELECT id FROM users WHERE id=:id"), {"id": actor}) == actor
            )

        upgraded = _alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr
        checked = _alembic("check")
        assert checked.returncode == 0, checked.stderr
    finally:
        engine.dispose()


@pytest.mark.security
def test_mfa_budget_migration_refuses_to_restore_spent_attempts_on_downgrade() -> None:
    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    actor = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            connection.execute(
                _HISTORICAL_USER_INSERT, {"id": actor, "email": f"{actor}@example.com"}
            )
            connection.execute(
                text("INSERT INTO user_mfa_attempts (user_id, totp_failures) VALUES (:id, 1)"),
                {"id": actor},
            )
        refused = _alembic("downgrade", "0395_mfa_policy")
        assert refused.returncode != 0 and "MFA failure budgets are not empty" in refused.stderr
        with engine.begin() as connection:
            assert (
                connection.scalar(
                    text("SELECT totp_failures FROM user_mfa_attempts WHERE user_id=:id"),
                    {"id": actor},
                )
                == 1
            )
            connection.execute(
                text("UPDATE user_mfa_attempts SET totp_failures=0 WHERE user_id=:id"),
                {"id": actor},
            )
        downgraded = _alembic("downgrade", "0395_mfa_policy")
        assert downgraded.returncode == 0, downgraded.stderr
        with engine.connect() as connection:
            assert "user_mfa_attempts" not in inspect(connection).get_table_names()
            assert (
                connection.scalar(text("SELECT id FROM users WHERE id=:id"), {"id": actor}) == actor
            )
        restored = _alembic("upgrade", "head")
        assert restored.returncode == 0, restored.stderr
        checked = _alembic("check")
        assert checked.returncode == 0, checked.stderr
    finally:
        engine.dispose()


@pytest.mark.security
def test_mfa_budget_downgrade_rechecks_a_writer_that_commits_while_it_waits() -> None:
    upgraded = _alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    actor = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        with engine.begin() as setup:
            setup.execute(_HISTORICAL_USER_INSERT, {"id": actor, "email": f"{actor}@example.com"})
            setup.execute(
                text("INSERT INTO user_mfa_attempts (user_id) VALUES (:id)"), {"id": actor}
            )
        with engine.connect() as writer, engine.connect() as observer:
            transaction = writer.begin()
            try:
                writer.execute(
                    text("UPDATE user_mfa_attempts SET totp_failures=1 WHERE user_id=:id"),
                    {"id": actor},
                )
                downgrade = pool.submit(_alembic, "downgrade", "0395_mfa_policy")
                deadline = monotonic() + 15
                waiting = False
                while not downgrade.done() and monotonic() < deadline:
                    waiting = bool(
                        observer.scalar(
                            text(
                                "SELECT EXISTS(SELECT 1 FROM pg_locks "
                                "WHERE database=(SELECT oid FROM pg_database WHERE datname=current_database()) "
                                "AND relation='user_mfa_attempts'::regclass "
                                "AND mode='AccessExclusiveLock' AND NOT granted)"
                            )
                        )
                    )
                    if waiting:
                        break
                    sleep(0.02)
                assert waiting, "Downgrade did not reach its table lock while the writer held it"
                transaction.commit()
                refused = downgrade.result(timeout=15)
                assert refused.returncode != 0, (
                    "Downgrade discarded a newly committed spent attempt"
                )
                assert "MFA failure budgets are not empty" in refused.stderr
                assert (
                    observer.scalar(
                        text("SELECT totp_failures FROM user_mfa_attempts WHERE user_id=:id"),
                        {"id": actor},
                    )
                    == 1
                )
            finally:
                if transaction.is_active:
                    transaction.rollback()
    finally:
        pool.shutdown(wait=True)
        with engine.begin() as cleanup:
            cleanup.execute(text("DELETE FROM users WHERE id=:id"), {"id": actor})
        engine.dispose()


def test_mcp_connection_archive_migration_adds_and_drops_the_column() -> None:
    def columns() -> set[str]:
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.connect() as db:
                return set(
                    db.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'mcp_connections'"
                        )
                    ).scalars()
                )
        finally:
            engine.dispose()

    assert _alembic("upgrade", "head").returncode == 0
    assert "archived_at" in columns()
    assert _alembic("downgrade", "0523_skill_archive").returncode == 0
    assert "archived_at" not in columns()
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert "archived_at" in columns()


def test_archive_stop_task_migration_admits_tasks_and_drops_them_on_downgrade() -> None:
    def check() -> str:
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.connect() as db:
                return db.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'agent_archive_stops_ck_agent_archive_stop_kind_check'"
                    )
                ).scalar_one()
        finally:
            engine.dispose()

    assert _alembic("upgrade", "head").returncode == 0
    assert "'task'" in check()
    assert _alembic("downgrade", "0524_mcp_connection_archive").returncode == 0
    assert "'task'" not in check() and "'embed'" in check()
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert "'task'" in check()


def test_oidc_vouch_marks_only_identities_unlinked_before_it_as_declined() -> None:
    """0401_oidc_vouch.py: an unlink made before the upgrade must still hold (#3736).

    Every update of an identity sets `user_id`, so one with no account and an
    `updated_at` was linked once and unlinked since; one never linked has no
    `updated_at`, and a linked one keeps being vouched as before.
    """
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = _alembic("downgrade", "0408_skill_improvement_search")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            user_id = uuid4()
            connection.execute(
                _HISTORICAL_USER_INSERT, {"id": user_id, "email": "vouch-upgrade@example.com"}
            )
            seed = text(
                "INSERT INTO channel_identities "
                "(id, platform, platform_user_id, server_url, user_id, is_active, updated_at) "
                "VALUES (gen_random_uuid(), 'matrix', :sender, 'https://m.example.org', :user, "
                "true, CASE WHEN :touched THEN now() END)"
            )
            connection.execute(
                seed, {"sender": "@never:example.org", "user": None, "touched": False}
            )
            connection.execute(
                seed, {"sender": "@unlinked:example.org", "user": None, "touched": True}
            )
            connection.execute(
                seed, {"sender": "@linked:example.org", "user": user_id, "touched": True}
            )
        result = _alembic("upgrade", "0401_oidc_vouch")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            declined = {
                sender: (declined, everywhere)
                for sender, declined, everywhere in connection.execute(
                    text(
                        "SELECT platform_user_id, vouch_declined, vouch_declined_everywhere "
                        "FROM channel_identities WHERE platform_user_id IN "
                        "('@never:example.org', '@unlinked:example.org', '@linked:example.org')"
                    )
                ).all()
            }
        # Not everywhere: no homeserver was mapped when these unlinks were made.
        assert declined == {
            "@never:example.org": (False, False),
            "@unlinked:example.org": (True, False),
            "@linked:example.org": (False, False),
        }
    finally:
        # Homeserver-bound rows left behind would refuse every later test's
        # downgrade past 0345_matrix_channel.py.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM channel_identities WHERE platform_user_id IN "
                    "('@never:example.org', '@unlinked:example.org', '@linked:example.org')"
                )
            )
            connection.execute(text("DELETE FROM users WHERE email = 'vouch-upgrade@example.com'"))
        engine.dispose()
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr


def test_api_key_revocation_migration_drops_its_rows_before_narrowing_the_checks() -> None:
    engine = create_engine(_url(MIGRATION_DATABASE))

    def columns() -> set[str]:
        with engine.connect() as db:
            return set(
                db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'api_keys'"
                    )
                ).scalars()
            )

    def preferences(user_id: object) -> list[str]:
        with engine.connect() as db:
            return list(
                db.execute(
                    text("SELECT event_type FROM notification_preferences WHERE user_id = :user"),
                    {"user": user_id},
                ).scalars()
            )

    user_id = uuid4()
    try:
        assert _alembic("upgrade", "head").returncode == 0
        assert "auto_revoke_warned_at" in columns()
        with engine.begin() as db:
            db.execute(_HISTORICAL_USER_INSERT, {"id": user_id, "email": f"{user_id}@example.com"})
            for event_type in ("api_key_revocation", "mentioned"):
                db.execute(
                    text(
                        "INSERT INTO notification_preferences "
                        "(id, user_id, event_type, channel, enabled) "
                        "VALUES (gen_random_uuid(), :user, :event, 'email', false)"
                    ),
                    {"user": user_id, "event": event_type},
                )

        result = _alembic("downgrade", "0529_channel_bot_deactivated_at")
        assert result.returncode == 0, result.stderr
        assert "auto_revoke_warned_at" not in columns()
        assert preferences(user_id) == ["mentioned"]

        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert "auto_revoke_warned_at" in columns()
    finally:
        with engine.begin() as db:
            db.execute(
                text("DELETE FROM notification_preferences WHERE user_id = :user"),
                {"user": user_id},
            )
            db.execute(text("DELETE FROM users WHERE id = :user"), {"user": user_id})
        engine.dispose()
        _alembic("upgrade", "head")


def test_picture_warnings_and_cache_round_trip_keeps_documents_and_matches_models() -> None:
    reset = _alembic("downgrade", "base")
    assert reset.returncode == 0, reset.stderr
    previous = "0413_merge_chat_embedding"
    result = _alembic("upgrade", previous)
    assert result.returncode == 0, result.stderr
    document = uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO rag_documents (id, collection_name, filename, filesize, "
                    "filetype, status, chunk_count) "
                    "VALUES (:id, 'docs', 'a.pdf', 1, 'pdf', 'done', 1)"
                ),
                {"id": document},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.begin() as connection:
            columns = {
                column["name"]: column
                for column in inspect(connection).get_columns("rag_documents")
            }
            assert columns["ingestion_warnings"]["nullable"]
            assert (
                connection.scalar(
                    text("SELECT ingestion_warnings FROM rag_documents WHERE id=:id"),
                    {"id": document},
                )
                is None
            )
            connection.execute(
                text(
                    "INSERT INTO rag_image_descriptions (id, rag_document_id, image_sha256, "
                    "model, settings_hash, description) "
                    "VALUES (:id, :document, :sha, 'm', :hash, 'd')"
                ),
                {"id": uuid4(), "document": document, "sha": "1" * 64, "hash": "2" * 64},
            )
            connection.execute(text("DELETE FROM rag_documents WHERE id=:id"), {"id": document})
            assert connection.scalar(text("SELECT count(*) FROM rag_image_descriptions")) == 0
        result = _alembic("check")
        assert result.returncode == 0, result.stderr
        result = _alembic("downgrade", previous)
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            inspector = inspect(connection)
            assert "rag_image_descriptions" not in inspector.get_table_names()
            assert "ingestion_warnings" not in {
                column["name"] for column in inspector.get_columns("rag_documents")
            }
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()


class TestCalendarPresenceStartsOffForExistingCalendars:
    """Consent to connect a calendar never enables sharing busy times."""

    def test_calendar_presence_requires_opt_in_even_for_accounts_connected_later(self) -> None:
        # From head and back: upgrading to an older revision does nothing to a
        # database already past it, so the migration under test would never run.
        top = _alembic("upgrade", "head")
        assert top.returncode == 0, top.stderr
        before = _alembic("downgrade", "0500_user_statuses")
        assert before.returncode == 0, before.stderr
        people = {
            name: uuid4()
            for name in ("google", "microsoft", "switched_off", "pending", "slack", "none")
        }
        accounts = {
            # Each: provider, OAuth payload, static token, switched on.
            "google": ("google", "sealed", None, True),
            "microsoft": ("microsoft", None, "sealed", True),
            "switched_off": ("google", "sealed", None, False),
            "pending": ("google", None, None, True),
            "slack": ("slack", "sealed", None, True),
        }
        engine = create_engine(_url(MIGRATION_DATABASE))
        try:
            with engine.begin() as connection:
                for person in people.values():
                    connection.execute(
                        text(
                            "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                        ),
                        {"id": person, "email": f"{person}@example.com"},
                    )
                for name, (provider, payload, token, enabled) in accounts.items():
                    connection.execute(
                        text(
                            "INSERT INTO mcp_connections (id, user_id, scope, purpose, name, url, "
                            "secret_key_version, account_email, is_enabled, auth_type, catalog_key, "
                            "oauth_payload, auth_token) VALUES (:id, :user, 'user', 'account', :name, "
                            "'https://example.com', 1, :email, :enabled, 'oauth', :provider, :payload, :token)"
                        ),
                        {
                            "id": uuid4(),
                            "user": people[name],
                            "name": f"account-{name}",
                            "email": f"{name}@example.com",
                            "enabled": enabled,
                            "provider": provider,
                            "payload": payload,
                            "token": token,
                        },
                    )
            up = _alembic("upgrade", "0501_user_calendar_presence")
            assert up.returncode == 0, up.stderr
            later = uuid4()
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)"
                    ),
                    {"id": later, "email": f"{later}@example.com"},
                )
                shown = dict(
                    connection.execute(
                        text("SELECT id, calendar_presence FROM users WHERE id = ANY(:ids)"),
                        {"ids": [*people.values(), later]},
                    ).all()
                )
            assert set(shown) == {*people.values(), later}
            assert all(value is False for value in shown.values())
            again = _alembic("downgrade", "0500_user_statuses")
            assert again.returncode == 0, again.stderr
        finally:
            engine.dispose()
            top = _alembic("upgrade", "head")
            assert top.returncode == 0, top.stderr


def test_feishu_migration_ties_region_and_app_to_the_platform_and_guards_downgrade() -> None:
    """The preview accepts a Feishu bot and surface, refuses a half-described one, and will not
    downgrade over a customer's Feishu channel."""
    result = _alembic("downgrade", "base")
    assert result.returncode == 0, result.stderr
    result = _alembic("upgrade", "0513_feishu_channel")
    assert result.returncode == 0, result.stderr
    engine = create_engine(_url(MIGRATION_DATABASE))
    org_id, bot_id, plain_id, exposure_id = (uuid4() for _ in range(4))
    bot = (
        "INSERT INTO channel_bots (id, organization_id, platform, name, token_encrypted, "
        "secret_key_version, is_active, webhook_mode, access_policy, feishu_region, "
        "feishu_app_id, feishu_tenant_key) VALUES (:id, :org, :platform, 'bot', 'sealed', 1, true, true, '{}', "
        ":region, :app, CASE WHEN :platform = 'feishu' THEN 't_cn' END)"
    )
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                text(bot),
                {
                    "id": plain_id,
                    "org": org_id,
                    "platform": "telegram",
                    "region": None,
                    "app": None,
                },
            )
            connection.execute(
                text(bot),
                {
                    "id": bot_id,
                    "org": org_id,
                    "platform": "feishu",
                    "region": "intl",
                    "app": "cli_a1b2c3d4e5",
                },
            )
            connection.execute(
                text(
                    "INSERT INTO agent_exposures (id, organization_id, agent_id, surface, "
                    "channel_bot_id, is_active) VALUES (:id, :org, :agent, 'feishu', :bot, true)"
                ),
                {"id": exposure_id, "org": org_id, "agent": uuid4(), "bot": bot_id},
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            assert inspect(connection).has_table("artifact_files")
            assert (
                connection.scalar(
                    text("SELECT channel_bot_id FROM agent_exposures WHERE id = :id"),
                    {"id": exposure_id},
                )
                == bot_id
            )
        for platform, region, app in (
            ("feishu", None, "cli_a1b2c3d4e5"),
            ("feishu", "eu", "cli_a1b2c3d4e5"),
            ("feishu", "cn", None),
            ("telegram", "cn", "cli_a1b2c3d4e5"),
        ):
            with pytest.raises(IntegrityError), engine.begin() as connection:
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(
                    text(bot),
                    {
                        "id": uuid4(),
                        "org": org_id,
                        "platform": platform,
                        "region": region,
                        "app": app,
                    },
                )
        refused = _alembic("downgrade", "0512_chat_source_rooms")
        assert refused.returncode != 0
        assert "delete the Feishu bots" in refused.stderr
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM agent_exposures WHERE id = :id"), {"id": exposure_id}
            )
            connection.execute(text("DELETE FROM channel_bots WHERE id = :id"), {"id": bot_id})
        result = _alembic("downgrade", "0512_chat_source_rooms")
        assert result.returncode == 0, result.stderr
        with engine.connect() as connection:
            columns = set(
                connection.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'channel_bots'"
                    )
                )
            )
            assert not columns & {"feishu_region", "feishu_app_id", "feishu_tenant_key"}
            for table in ("feishu_card_receipts", "feishu_card_events"):
                assert (
                    connection.scalar(text("SELECT to_regclass(:table)"), {"table": table}) is None
                )
            assert connection.scalar(
                text("SELECT 1 FROM channel_bots WHERE id = :id"), {"id": plain_id}
            )
        result = _alembic("upgrade", "head")
        assert result.returncode == 0, result.stderr
    finally:
        engine.dispose()
