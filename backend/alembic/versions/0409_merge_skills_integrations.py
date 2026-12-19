"""Join the released skill search migration with the integration history.

Keep both parent revisions intact so a database already on either head applies
only the migrations it is missing before Alembic records this shared head.
"""

revision: str = "0409_merge_skills_integrations"
down_revision: tuple[str, ...] = ("0408_skill_improvement_search", "0401_merge_sync_schedule")
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
