"""Let a model profile tell its gateway which member each request is for.

`model_profiles.member_assertion` holds how a profile on the organization's own
OpenAI-compatible gateway signs, into each request, the member the run is for,
as described by `app.schemas.model_profile.MemberAssertion` (the vault id of the
signing key among its settings, never the key). A JSON column rather than one
column per setting, because it is one contract read and written whole, and
null - every existing profile - asserts nobody. The key stays in the vault; deleting it
leaves the id behind and refuses the profile's runs, as a deleted provider key
does, rather than sending them unsigned.

Downgrade drops the column, and with it every profile's choice to assert.

Revision ID: 0522_model_member_assertion
Revises: 0521_zalo_channel
Create Date: 2026-12-26
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0522_model_member_assertion"
down_revision: str = "0521_zalo_channel"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "model_profiles", sa.Column("member_assertion", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("model_profiles", "member_assertion")
