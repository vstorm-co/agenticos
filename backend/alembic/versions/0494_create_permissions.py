"""Give stored credential scopes the new per-resource create permissions.

Creating an agent, a collection, a skill, a context file, a stored key, a page,
a dataset, an event source or a project used to be checked as `<resource>:edit`
held at any scope. Each now has its own `<resource>:create`, which every
built-in role holds exactly where it holds the matching `edit`, so no member
gains or loses anything.

Credentials are the exception: an API key, an OAuth grant and its refresh
tokens store the scopes they were issued with, and a run started by a key keeps
a copy (`key_scopes`) that its approval resumes are checked against. Without
this backfill every one of them would lose the ability to create what it could
create yesterday. Each stored list that holds `<resource>:edit` gains
`<resource>:create`; a list that already has it is left alone. Owners and admins
who wanted a key to edit but never create can narrow it afterwards.

Downgrade removes the added values. Code before this revision ignores scope
strings it does not know, so a list that still carried them would be harmless,
but removing them keeps a downgraded database the shape that code wrote.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0494_create_permissions"
down_revision: str | None = "0493_sync_source_created_by"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RESOURCES = (
    "agents",
    "collections",
    "skills",
    "context",
    "secrets",
    "artifacts",
    "datasets",
    "event_sources",
    "projects",
)
# (table, column): the issued scopes of a credential, or a run's copy of them.
_SCOPE_COLUMNS = (
    ("api_keys", "scopes"),
    ("oauth_grants", "scopes"),
    ("oauth_refresh_tokens", "scopes"),
    ("agent_runs", "key_scopes"),
    ("workflow_runs", "key_scopes"),
)


def upgrade() -> None:
    for table, column in _SCOPE_COLUMNS:
        for resource in _RESOURCES:
            op.execute(
                f"UPDATE {table} SET {column} = {column} || '[\"{resource}:create\"]'::jsonb "
                f"WHERE {column} @> '[\"{resource}:edit\"]'::jsonb "
                f"AND NOT {column} @> '[\"{resource}:create\"]'::jsonb"
            )


def downgrade() -> None:
    for table, column in _SCOPE_COLUMNS:
        for resource in _RESOURCES:
            op.execute(
                f"UPDATE {table} SET {column} = {column} - '{resource}:create' "
                f"WHERE {column} @> '[\"{resource}:create\"]'::jsonb"
            )
