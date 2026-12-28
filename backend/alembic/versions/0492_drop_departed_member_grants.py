"""Delete the grants left behind by people who are no longer members.

Ending a membership used to keep every grant made to the person directly
(#3868). Those rows still mattered: a widget, hosted page or channel binding the
person had published lent the grant's level instead of the Viewer role a
departed publisher falls back to, and inviting the person back restored every
old share. `end_membership` now deletes them; this removes the ones left by
removals before it did.

A grant to a person is only ever made to a member of its organization
(`SharingService.share_with_user` refuses anyone else), so a grant naming
somebody with no membership there is exactly such a leftover. Group grants are
not touched. A deactivated account keeps its membership row and its grants.

The rows are not restored on downgrade: they named access nobody should hold.

Revision ID: 0492_drop_departed_member_grants
Revises: 0491_tool_call_ui_visibility
Create Date: 2026-12-08
"""

from alembic import op

revision: str = "0492_drop_departed_member_grants"
down_revision: str = "0491_tool_call_ui_visibility"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM resource_grants AS grant_row
        WHERE grant_row.subject_user_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM organization_members AS member
            WHERE member.organization_id = grant_row.organization_id
              AND member.user_id = grant_row.subject_user_id
          )
        """
    )


def downgrade() -> None:
    """Nothing to undo: the deleted grants are not recreated."""
