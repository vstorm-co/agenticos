"""Let a saved table view be a calendar or a timeline.

Both kinds place records by date columns named in the view's own `config`
(`calendar` and `timeline` blocks of `TableViewConfig`), so nothing else in the
table changes: only the check that names the allowed kinds widens. A stored
view's config without either block stays valid, since both are optional.

Downgrade refuses while a calendar or timeline view exists, rather than deleting
views a person saved: remove them first.

Revision ID: 0427_calendar_timeline_views
Revises: 0426_rag_document_parse_dispatch
Create Date: 2026-12-08
"""

from alembic import op

revision: str = "0427_calendar_timeline_views"
down_revision: str = "0426_rag_document_parse_dispatch"
branch_labels: None = None
depends_on: None = None

_NAME = "table_views_kind_check"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "table_views", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "table_views", "kind IN ('table', 'kanban', 'list', 'calendar', 'timeline')"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM table_views WHERE kind IN ('calendar', 'timeline')) THEN
                RAISE EXCEPTION 'Calendar or timeline views exist; delete them before downgrading';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f(_NAME), "table_views", type_="check")
    op.create_check_constraint(op.f(_NAME), "table_views", "kind IN ('table', 'kanban', 'list')")
