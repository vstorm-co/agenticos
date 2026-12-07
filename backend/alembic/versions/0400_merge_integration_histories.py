"""Join the released schema with the WhatsApp and Dropbox histories.

Each parent may already be applied to a database. Keep their IDs and operations
intact so upgrading from any parent applies only the missing branches.
"""

revision: str = "0400_merge_integration_histories"
down_revision: tuple[str, ...] = (
    "0399_account_sessions",
    "0380_whatsapp_customer_phone",
    "0393_sync_source_cred_refused",
)
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
