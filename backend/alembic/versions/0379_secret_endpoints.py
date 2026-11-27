"""Record on each vault key the base URLs it may be sent under.

Several places pair a key with an address a member types: a model profile's
endpoint, a collection's embedding endpoint, a sandbox service, an external
agent, and the addresses some capabilities take. From this revision the key goes
only to a base URL stored with it, and those are written only together with the
key's value.

The backfill stores every pairing that exists today, the full base URL without
query or fragment, so nothing that runs now stops. It takes those pairings as
they are: a key somebody has already pointed at a host it should not reach keeps
that host until an administrator removes it by replacing the value.

Downgrade drops the column; the code before this revision sends a key to any
address it is paired with.
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0379_secret_endpoints"
down_revision: str | None = "0374_case_from_conversation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAIRS = """
    SELECT secret_id AS secret_id, base_url AS url FROM model_profiles
     WHERE secret_id IS NOT NULL AND base_url IS NOT NULL
    UNION
    SELECT embedding_secret_id, embedding_base_url FROM knowledge_bases
     WHERE embedding_secret_id IS NOT NULL AND embedding_base_url IS NOT NULL
    UNION
    SELECT secret_id, base_url FROM sandbox_connections
     WHERE secret_id IS NOT NULL AND base_url IS NOT NULL
    UNION
    SELECT secret_id, endpoint_url FROM external_agents
     WHERE secret_id IS NOT NULL
"""


def upgrade() -> None:
    op.add_column(
        "organization_secrets",
        sa.Column("endpoints", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
    )
    bind = op.get_bind()
    endpoints: dict[Any, set[str]] = {}
    for secret_id, url in bind.execute(sa.text(_PAIRS)):
        endpoints.setdefault(secret_id, set()).add(_base(url))
    for secret_id, urls in endpoints.items():
        bind.execute(
            sa.text(
                "UPDATE organization_secrets SET endpoints = CAST(:urls AS jsonb) WHERE id = :id"
            ),
            {"urls": json.dumps(sorted(urls)), "id": secret_id},
        )


def downgrade() -> None:
    op.drop_column("organization_secrets", "endpoints")


def _base(url: str) -> str:
    return url.strip().split("#", 1)[0].split("?", 1)[0]
