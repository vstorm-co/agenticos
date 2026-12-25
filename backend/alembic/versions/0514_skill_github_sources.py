"""Skills that follow a public GitHub folder.

`skill_github_sources` links a skill to one folder of one branch and keeps the one
update waiting for approval. `skill_versions.origin` records the repository, branch,
folder and commit an imported version came from, and the source `github` says so.

**Downgrade** drops the links and the commits: an imported version then reads as an
edit, which is all the older schema can say, and its skill becomes editable here.

Revision ID: 0514_skill_github_sources
Revises: 0513_feishu_channel
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0514_skill_github_sources"
down_revision = "0513_feishu_channel"
branch_labels = None
depends_on = None

_SOURCES = (
    "'backfill', 'created', 'edit', 'resources', 'library', 'workspace', 'improve', "
    "'restore', 'catch_up', 'from_fork'"
)
_SOURCE_CHECK = "skill_versions_ck_skill_version_source_check"
_ORIGIN_CHECK = "skill_versions_ck_skill_version_origin_check"


def upgrade() -> None:
    op.create_table(
        "skill_github_sources",
        sa.Column("skill_id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("repository", sa.String(140), nullable=False),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("branch", sa.String(255), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("commit_sha", sa.String(40), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", sa.String(32), nullable=True),
        sa.Column("auto_publish", sa.String(8), nullable=False),
        sa.Column("auto_publish_by_user_id", sa.UUID(), nullable=True),
        sa.Column("candidate_sha", sa.String(40), nullable=True),
        sa.Column("candidate_found_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("candidate", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "auto_publish IN ('off', 'on', 'paused')",
            name=op.f("skill_github_sources_ck_skill_github_auto_publish_check"),
        ),
        sa.CheckConstraint(
            "(candidate_sha IS NULL) = (candidate IS NULL)",
            name=op.f("skill_github_sources_ck_skill_github_candidate_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("skill_github_sources_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            name=op.f("skill_github_sources_skill_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["auto_publish_by_user_id"],
            ["users.id"],
            name=op.f("skill_github_sources_auto_publish_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("skill_id", name=op.f("skill_github_sources_pkey")),
    )
    for column in ("organization_id", "auto_publish_by_user_id"):
        op.create_index(
            op.f(f"skill_github_sources_{column}_idx"), "skill_github_sources", [column]
        )
    op.create_index("ix_skill_github_sources_due", "skill_github_sources", ["next_check_at"])
    op.create_index(
        "ix_skill_github_sources_branch", "skill_github_sources", ["repository", "branch"]
    )
    op.add_column("skill_versions", sa.Column("origin", postgresql.JSONB(), nullable=True))
    op.drop_constraint(op.f(_SOURCE_CHECK), "skill_versions", type_="check")
    op.create_check_constraint(
        op.f(_SOURCE_CHECK), "skill_versions", f"source IN ({_SOURCES}, 'github')"
    )
    op.create_check_constraint(
        op.f(_ORIGIN_CHECK), "skill_versions", "(source = 'github') = (origin IS NOT NULL)"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_ORIGIN_CHECK), "skill_versions", type_="check")
    op.execute("UPDATE skill_versions SET source = 'edit' WHERE source = 'github'")
    op.drop_constraint(op.f(_SOURCE_CHECK), "skill_versions", type_="check")
    op.create_check_constraint(op.f(_SOURCE_CHECK), "skill_versions", f"source IN ({_SOURCES})")
    op.drop_column("skill_versions", "origin")
    op.drop_table("skill_github_sources")
