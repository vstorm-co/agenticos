"""Migration `0455_image_prompt_exhaustive`: the old default prompt becomes the new one.

Only a knowledge base still holding the old default word for word is changed; a
prompt somebody wrote, and every other setting beside it, stays. Run against
real PostgreSQL, on a scratch database holding only the one table it touches.
"""

import importlib.util
import json
import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, create_engine, text

from app.core.config import settings
from app.services.rag.image_describer import IMAGE_DESCRIPTION_PROMPT

SCRATCH_DATABASE = f"agenticos_image_prompt_test_p{os.getpid()}"
_MIGRATION = Path(__file__).parents[1] / "alembic" / "versions" / "0455_image_prompt_exhaustive.py"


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
    spec = importlib.util.spec_from_file_location("image_prompt_migration", _MIGRATION)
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
        yield scratch
    finally:
        scratch.dispose()
        _outside_a_transaction(maintenance, drop)


def _run(engine: Engine, direction: str) -> None:
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        getattr(_migration(), direction)()


def _prompts(engine: Engine) -> dict[int, object]:
    with engine.begin() as connection:
        rows = connection.execute(text("SELECT id, ingestion_config FROM knowledge_bases"))
        return {row[0]: row[1] for row in rows}


def test_the_built_in_prompt_is_frozen_as_it_ships() -> None:
    # Frozen in the revision so a later edit cannot change what it did; equal
    # today, so a base it migrates reads as one using the standard prompt.
    assert _migration().NEW_PROMPT == IMAGE_DESCRIPTION_PROMPT


def test_only_the_old_default_is_replaced_and_it_comes_back(engine: Engine) -> None:
    old = _migration().OLD_PROMPT
    kept = {"chunk_size": 900, "describe_images": True}
    configs = {
        1: {**kept, "image_description": {"prompt": old, "temperature": 0.2}},
        2: {**kept, "image_description": {"prompt": "Name the part numbers."}},
        3: {**kept},
    }
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS knowledge_bases"))
        connection.execute(
            text("CREATE TABLE knowledge_bases (id int PRIMARY KEY, ingestion_config jsonb)")
        )
        for key, config in configs.items():
            connection.execute(
                text("INSERT INTO knowledge_bases VALUES (:id, CAST(:config AS jsonb))"),
                {"id": key, "config": json.dumps(config)},
            )

    _run(engine, "upgrade")
    upgraded = _prompts(engine)

    assert upgraded[1] == {
        **kept,
        "image_description": {"prompt": IMAGE_DESCRIPTION_PROMPT, "temperature": 0.2},
    }
    assert upgraded[2] == configs[2]
    assert upgraded[3] == configs[3]

    _run(engine, "downgrade")

    assert _prompts(engine) == configs
