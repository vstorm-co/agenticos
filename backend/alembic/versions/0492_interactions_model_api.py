"""Allow Google profiles to choose the Interactions API without moving existing profiles."""

from alembic import op

revision: str = "0492_interactions_model_api"
down_revision: str = "0491_tool_call_ui_visibility"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.drop_constraint("ck_model_profile_api", "model_profiles", type_="check")
    op.create_check_constraint(
        "ck_model_profile_api",
        "model_profiles",
        "api IN ('chat', 'responses', 'decisions', 'interactions')",
    )


def downgrade() -> None:
    # Moving a profile to another API silently changes what its runs send, so refuse instead.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM model_profiles WHERE api = 'interactions') THEN "
        "RAISE EXCEPTION 'Move Interactions API model profiles to another API before downgrading'; "
        "END IF; END $$"
    )
    op.drop_constraint("ck_model_profile_api", "model_profiles", type_="check")
    op.create_check_constraint(
        "ck_model_profile_api", "model_profiles", "api IN ('chat', 'responses', 'decisions')"
    )
