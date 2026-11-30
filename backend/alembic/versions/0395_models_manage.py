"""Give stored credential scopes `models:manage` beside `connections:manage`.

Creating, changing and deleting a model profile moved from `connections:manage`
to its own `models:manage`, which only Owner and Admin hold: an edit moves every
agent on the profile, including agents the editor cannot edit, and a profile
without a key can be pointed at any host.

A credential keeps the scopes it was issued with, and a run started by a key
keeps a copy, so without this backfill every key an Owner or Admin issued for
model work would lose it. Each stored list holding `connections:manage` gains
`models:manage`. That widens no key: a key holds only what its issuer's role holds
now, so a Builder's key gains nothing it can use.

Downgrade removes the added value, which older code ignores in any case.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0395_models_manage"
down_revision: str | None = "0394_custom_roles"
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
