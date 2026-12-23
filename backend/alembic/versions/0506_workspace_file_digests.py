"""Keep a sha256 of each stored file beside the document, for reads by path.

Existing documents are not hashed here: that would read every stored file while the
chain's one transaction holds its locks. Their column stays null, a check reads the
files as before, and the next write fills it in.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0506_workspace_file_digests"
down_revision = "0505_global_room"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_workspaces",
        sa.Column("file_digests", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_workspaces", "file_digests")
