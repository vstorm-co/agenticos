"""Let an embedding connection state what its endpoint charges.

`service_connections.price_per_million_tokens` is US dollars per million input
tokens. An organization with a monthly dollar budget refused every Test, index
and search through a custom embedding endpoint whose model `genai-prices` does
not list - a self-hosted `bge-m3`, a gateway's own name - because the cap could
not be enforced on an unknown price. The operator who registers the endpoint
knows the price, including that it is zero, so the connection carries it, as a
model profile carries its `custom_pricing`.

A CHECK, `service_connections_price_embedding_check`, keeps it on `embedding`
rows: OCR and document parsing are not billed by the token. No backfill: null is
the behaviour every existing row had. Downgrade drops the constraint and the
column.

The revision keeps the `0400_` id it was first applied under on a downstream
deployment, so that database does not have to be stamped by hand; it follows
`0412_mention_notifications` in the chain regardless of its number.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0400_embedding_endpoint_price"
down_revision: str | None = "0412_mention_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "service_connections",
        sa.Column("price_per_million_tokens", sa.Numeric(precision=13, scale=6), nullable=True),
    )
    op.create_check_constraint(
        "price_embedding",
        "service_connections",
        "price_per_million_tokens IS NULL OR kind = 'embedding'",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("service_connections_price_embedding_check"), "service_connections", type_="check"
    )
    op.drop_column("service_connections", "price_per_million_tokens")
