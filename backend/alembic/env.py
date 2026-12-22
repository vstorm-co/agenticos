"""Alembic migration environment."""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

from collections.abc import Mapping, Sequence

from alembic import context
from sqlalchemy import column, engine_from_config, event, or_, pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.schema import AddConstraint, CheckConstraint, DropConstraint
from sqlalchemy.sql import Executable
from sqlalchemy.sql.elements import TextClause

from app.core.config import settings
from app.core.logging import setup_logging
from app.db.base import Base
from app.db.vector_tables import is_runtime_vector_table

# Import all models here to ensure they are registered with metadata
from app.db.models.user import User  # noqa: F401
from app.db.models.conversation import Conversation, Message, ToolCall  # noqa: F401
from app.db.models.message_rating import MessageRating  # noqa: F401
from app.db.models.message_reaction import MessageReaction  # noqa: F401
from app.db.models.session import Session  # noqa: F401
from app.db.models.chat_file import ChatFile  # noqa: F401
from app.db.models.rag_document import RAGDocument  # noqa: F401
from app.db.models.sync_log import SyncLog  # noqa: F401
from app.db.models.sync_source import SyncSource  # noqa: F401
from app.db.models.organization import Invitation, Organization, OrganizationMember  # noqa: F401
from app.db.models.audit_log import AppAdminAuditLog  # noqa: F401
from app.db.models.audit_checkpoint import AppAdminAuditCheckpoint  # noqa: F401
from app.db.models.knowledge_base import KnowledgeBase  # noqa: F401

config = context.config

setup_logging()
target_metadata = Base.metadata


# Ensure SQLite data directory exists before connecting


def get_url() -> str:
    """Get database URL from settings."""
    return settings.DATABASE_URL_SYNC


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def include_name(name: str | None, type_: str, parent_names: dict[str, str | None]) -> bool:
    """Keep the vector store's runtime tables out of the comparison.

    `alembic check` and `--autogenerate` compare the whole database against the
    models, so every `rag_<collection>` table the store created at runtime read as a
    table to drop, and `check` exited non-zero on any database that had ever ingested
    a document. What it is meant to catch is a model change with no migration; what it
    caught was somebody having used the product (#288).

    The test is narrow on purpose - `rag_documents` is a model table, and excluding it
    would silence real drift in the one table this project ingests through.
    `app/db/vector_tables.py` explains why both halves of that test are needed.

    `parent_names` is unused and stays because Alembic decides this signature, not
    us. It carried the `agent_memory_facts.embedding` exclusion until the facts
    table left the schema with the native semantic store (#1470).
    """
    if type_ == "table" and name is not None:
        return not is_runtime_vector_table(name, metadata=target_metadata)
    return True


_PARALLEL_CHECK_VALUES = {
    ("agent_exposures", "agent_exposures_ck_exposure_surface_check"): (
        "surface",
        ("google_chat", "whatsapp"),
    ),
    ("notifications", "ck_notifications_event_type"): (
        "event_type",
        ("mentioned", "channel_binding_requested", "channel_binding_decided"),
    ),
    ("notification_preferences", "ck_notification_preferences_event_type"): (
        "event_type",
        ("mentioned", "channel_binding_requested", "channel_binding_decided"),
    ),
}


def _preserve_parallel_channel_checks(connection: Connection) -> None:
    """Keep the other history's values when a historical migration rewrites a check.

    Google Chat and mentions landed on main while native integrations were on
    a separate migration history. Both histories already have revision IDs in use.
    Their old CHECK definitions know only their own additions. Preserve a value
    allowed by the old constraint unless the migration explicitly deletes its
    rows during a downgrade. The merge revision installs the final union.
    """
    previous: dict[tuple[str, str], set[str]] = {}
    removed: dict[tuple[str, str], set[str]] = {}

    def preserve(
        conn: Connection,
        statement: Executable,
        _multiparams: Sequence[Mapping[str, object]],
        _params: Mapping[str, object],
        _execution_options: Mapping[str, object],
    ) -> None:
        if isinstance(statement, TextClause):
            sql = " ".join(statement.text.split())
            for key, (field, values) in _PARALLEL_CHECK_VALUES.items():
                if sql.startswith(f"DELETE FROM {key[0]} WHERE {field} "):
                    removed[key] = {value for value in values if f"'{value}'" in sql}
            return
        if not isinstance(statement, (DropConstraint, AddConstraint)):
            return
        constraint = statement.element
        if not isinstance(constraint, CheckConstraint):
            return
        table = constraint.table.name
        name = str(constraint.name)
        key = next(
            (
                spec
                for spec in _PARALLEL_CHECK_VALUES
                if spec[0] == table and name in (spec[1], f"{table}_{spec[1]}_check")
            ),
            None,
        )
        if key is None:
            return
        field, values = _PARALLEL_CHECK_VALUES[key]
        if isinstance(statement, DropConstraint):
            definition = conn.scalar(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = to_regclass(:relation) AND conname = :constraint"
                ),
                {
                    "relation": constraint.table.fullname,
                    "constraint": conn.dialect.identifier_preparer.format_constraint(
                        constraint, _alembic_quote=False
                    ),
                },
            )
            previous[key] = {value for value in values if f"'{value}'" in (definition or "")}
            return
        keep = previous.pop(key, set()) - removed.pop(key, set())
        missing = {value for value in keep if f"'{value}'" not in str(constraint.sqltext)}
        if missing:
            constraint.sqltext = or_(constraint.sqltext, column(field).in_(sorted(missing)))

    event.listen(connection, "before_execute", preserve)


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        # A statement's values can be personal data: keep them out of error logs.
        hide_parameters=True,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_name=include_name,
        )

        with context.begin_transaction():
            _preserve_parallel_channel_checks(connection)
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
