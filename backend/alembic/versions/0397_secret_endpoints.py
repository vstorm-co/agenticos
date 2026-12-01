"""Record on each vault key the base URLs it may be sent under.

Several places pair a key with an address a member types: a model profile's
endpoint, a collection's embedding endpoint, a sandbox service, an external
agent, and the addresses some capabilities take. From this revision the key goes
only to a base URL stored with it, and those are written only together with the
key's value.

The backfill stores every pairing that exists today, the full base URL without
query or fragment, so nothing that runs now stops - including the addresses an
agent's draft or any of its versions gives the coding agent and the browser. It
takes those pairings as they are: a key somebody has already pointed at a host it
should not reach keeps that host until an administrator removes it by replacing
the value. A pairing contributes only to a key in its own organization;
unfinished drafts may contain references that would be refused at publish.

Downgrade drops the column; the code before this revision sends a key to any
address it is paired with.
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0397_secret_endpoints"
down_revision: str | None = "0396_mfa_attempt_budgets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAIRS = """
    SELECT organization_id, secret_id AS secret_id, base_url AS url FROM model_profiles
     WHERE secret_id IS NOT NULL AND base_url IS NOT NULL
    UNION
    SELECT organization_id, embedding_secret_id, embedding_base_url FROM knowledge_bases
     WHERE embedding_secret_id IS NOT NULL AND embedding_base_url IS NOT NULL
    UNION
    SELECT organization_id, secret_id, base_url FROM sandbox_connections
     WHERE secret_id IS NOT NULL AND base_url IS NOT NULL
    UNION
    SELECT organization_id, secret_id, endpoint_url FROM external_agents
     WHERE secret_id IS NOT NULL
    UNION
    SELECT organization_id, secret_id, base_url FROM service_connections
     WHERE secret_id IS NOT NULL
"""


_SPECS = """
    SELECT organization_id, draft_spec FROM agents
     WHERE draft_spec::text LIKE '%coding_agent%' OR draft_spec::text LIKE '%browser_use%'
        OR draft_spec::text LIKE '%computer_use%'
    UNION ALL
    SELECT agents.organization_id, agent_versions.spec FROM agent_versions
      JOIN agents ON agents.id = agent_versions.agent_id
       AND agents.organization_id = agent_versions.organization_id
     WHERE spec::text LIKE '%coding_agent%' OR spec::text LIKE '%browser_use%'
        OR spec::text LIKE '%computer_use%'
"""


def upgrade() -> None:
    op.add_column(
        "organization_secrets",
        sa.Column("endpoints", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
    )
    bind = op.get_bind()
    endpoints: dict[tuple[str, str], set[str]] = {}
    for organization_id, secret_id, url in bind.execute(sa.text(_PAIRS)):
        if organization_id is not None:
            endpoints.setdefault((str(organization_id), str(secret_id)), set()).add(_base(url))
    for organization_id, spec in bind.execute(sa.text(_SPECS)):
        for secret_id, url in _spec_addresses(spec):
            endpoints.setdefault((str(organization_id), secret_id), set()).add(_base(url))
    for (organization_id, secret_id), urls in endpoints.items():
        bind.execute(
            sa.text(
                "UPDATE organization_secrets SET endpoints = CAST(:urls AS jsonb) "
                "WHERE id::text = :id AND organization_id::text = :organization_id"
            ),
            {"urls": json.dumps(sorted(urls)), "id": secret_id, "organization_id": organization_id},
        )


def downgrade() -> None:
    op.drop_column("organization_secrets", "endpoints")


def _base(url: str) -> str:
    return url.strip().split("#", 1)[0].split("?", 1)[0]


def _spec_addresses(node: Any) -> list[tuple[str, str]]:
    """Each (secret id, address) a spec's capability bindings send a key to.

    Walked whole, because an inline delegate carries capability bindings of its own.
    The coding agent sends its key to `base_url`, the browser to its hosted
    address or its proxy, whichever its connection uses, and computer use to its
    daemon when it drives one.
    """
    found: list[tuple[str, str]] = []
    if isinstance(node, list):
        for item in node:
            found.extend(_spec_addresses(item))
    elif isinstance(node, dict):
        config = node.get("config")
        secret_id = node.get("secret_id")
        if isinstance(config, dict) and isinstance(secret_id, str):
            if node.get("id") == "coding_agent":
                address = config.get("base_url")
            elif node.get("id") == "browser_use":
                connection = config.get("connection")
                address = (
                    config.get(f"{connection}_url") if connection in ("hosted", "proxy") else None
                )
            elif node.get("id") == "computer_use" and config.get("desktop") == "daemon":
                address = config.get("daemon_url")
            else:
                address = None
            if isinstance(address, str) and address.strip():
                found.append((secret_id, address))
        for value in node.values():
            found.extend(_spec_addresses(value))
    return found
