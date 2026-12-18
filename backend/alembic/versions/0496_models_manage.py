"""Give stored credential scopes `models:manage` beside `connections:manage`.

Owner, Admin and Builder retain model profile management under its own
permission. A credential keeps the scopes it was issued with, and a run
started by a key keeps a copy. Add the new permission to those stored lists
so existing keys keep working. The issuer's current role still limits access.

Downgrade removes the added value, which older code ignores in any case.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0496_models_manage"
down_revision: str | None = "0495_custom_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
        op.execute(
            f"UPDATE {table} SET {column} = {column} || '[\"models:manage\"]'::jsonb "
            f"WHERE {column} @> '[\"connections:manage\"]'::jsonb "
            f"AND NOT {column} @> '[\"models:manage\"]'::jsonb"
        )


def downgrade() -> None:
    for table, column in _SCOPE_COLUMNS:
        op.execute(
            f"UPDATE {table} SET {column} = {column} - 'models:manage' "
            f"WHERE {column} @> '[\"models:manage\"]'::jsonb"
        )
