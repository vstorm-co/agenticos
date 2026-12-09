"""Migration `0422_drop_departed_member_grants`: only a leaver's direct grants go.

Run against real PostgreSQL, on a scratch database holding only the two tables
the revision reads, with the columns it reads.
"""

import importlib.util
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, create_engine, text

from app.core.config import settings

SCRATCH_DATABASE = f"agenticos_departed_member_grants_test_p{os.getpid()}"
_MIGRATION = (
    Path(__file__).parents[1] / "alembic" / "versions" / "0422_drop_departed_member_grants.py"
)


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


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


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("departed_member_grants_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    maintenance = _url("postgres")
    if not _server_reachable(maintenance):
        pytest.skip("No database reachable - start one with `make docker-db`")
    drop = f'DROP DATABASE IF EXISTS "{SCRATCH_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{SCRATCH_DATABASE}"')
    scratch = create_engine(_url(SCRATCH_DATABASE))
    try:
        with scratch.begin() as connection:
            connection.execute(
                text("CREATE TABLE organization_members (organization_id uuid, user_id uuid)")
            )
            connection.execute(
                text(
                    "CREATE TABLE resource_grants (id uuid PRIMARY KEY, organization_id uuid,"
                    " subject_user_id uuid, subject_group_id uuid)"
                )
            )
        yield scratch
    finally:
        scratch.dispose()
        _outside_a_transaction(maintenance, drop)


def test_only_grants_to_people_no_longer_in_the_organization_are_deleted(engine: Engine) -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    stayed, left_a, group = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    grants = {
        "stayed": (org_a, stayed, None),
        "left-a": (org_a, left_a, None),
        "left-a-still-in-b": (org_b, left_a, None),
        "group": (org_a, None, group),
    }
    ids = {name: uuid.uuid4() for name in grants}
    with engine.begin() as connection:
        for org, user in ((org_a, stayed), (org_b, left_a)):
            connection.execute(
                text("INSERT INTO organization_members VALUES (:org, :user)"),
                {"org": org, "user": user},
            )
        for name, (org, user, group_id) in grants.items():
            connection.execute(
                text("INSERT INTO resource_grants VALUES (:id, :org, :user, :group)"),
                {"id": ids[name], "org": org, "user": user, "group": group_id},
            )

    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        _migration().upgrade()

    with engine.connect() as connection:
        kept = set(connection.execute(text("SELECT id FROM resource_grants")).scalars())
    assert kept == {ids["stayed"], ids["left-a-still-in-b"], ids["group"]}
