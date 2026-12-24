"""A self-hosted transcription server as a service connection of kind `speech`.

Speech to text reached a catalogued vendor at the vendor's own address, with a
vault key, and nothing else: a Whisper on the deployment's own network, behind an
OpenAI-compatible `/audio/transcriptions` route and often wanting no key, was not
reachable. `docs/ml-services.md` named the follow-up: a service connection of a new
kind, named in place of a key, as a collection names an embedding or an OCR server.

So `service_connections.kind` gains `speech` (six characters, inside
`VARCHAR(16)`), and the row gains `response_format`: `json`, `verbose_json` - how a
Whisper server states a recording's length - or null to send none. It is null for
every other kind.

The organization's speech-to-text default gains `speech_to_text_service_id`, the
connection its pair is sent to when the pair's provider is the one reached through a
connection (`openai_compatible`). It replaces the vendor key rather than sitting
beside it, which the check says. `SET NULL` on delete, as the key's own reference is.

A transcription's usage row gains `service_connection_id`, the server it was sent to,
as `secret_id` records the vendor key: indexed and `SET NULL`, as that one is.

Downgrade refuses while a `speech` connection exists, like `0366_docling_parser`,
and while an organization's pair is still `openai_compatible`, which the older code
would read as a vendor with no address.

Revision ID: 0513_speech_service_connections
Revises: 0512_chat_source_rooms
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0513_speech_service_connections"
down_revision: str = "0512_chat_source_rooms"
branch_labels: None = None
depends_on: None = None

_KIND_CHECK = "service_connections_ck_service_connections_kind_check"


def upgrade() -> None:
    op.execute(f"ALTER TABLE service_connections DROP CONSTRAINT {_KIND_CHECK}")
    op.execute(
        f"ALTER TABLE service_connections ADD CONSTRAINT {_KIND_CHECK} "
        "CHECK (kind IN ('embedding', 'ocr', 'document_parser', 'speech'))"
    )
    op.add_column(
        "service_connections", sa.Column("response_format", sa.String(length=16), nullable=True)
    )
    op.create_check_constraint(
        "speech_response_format",
        "service_connections",
        "response_format IS NULL OR "
        "(kind = 'speech' AND response_format IN ('json', 'verbose_json'))",
    )

    op.add_column(
        "organizations",
        sa.Column("speech_to_text_service_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("organizations_speech_to_text_service_id_fkey"),
        "organizations",
        "service_connections",
        ["speech_to_text_service_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("organizations_ck_organization_speech_service_needs_pair_check"),
        "organizations",
        "speech_to_text_service_id IS NULL OR "
        "(speech_to_text_provider IS NOT NULL AND speech_to_text_secret_id IS NULL)",
    )

    op.add_column(
        "ml_service_calls",
        sa.Column("service_connection_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        op.f("ml_service_calls_service_connection_id_idx"),
        "ml_service_calls",
        ["service_connection_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("ml_service_calls_service_connection_id_fkey"),
        "ml_service_calls",
        "service_connections",
        ["service_connection_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    connection = op.get_bind()
    count = connection.execute(
        sa.text("SELECT count(*) FROM service_connections WHERE kind = 'speech'")
    ).scalar_one()
    if count:
        raise RuntimeError(
            f"Cannot downgrade: {count} speech service connection(s) exist and the older "
            "constraint would reject them. Delete them first."
        )
    # Deleting the connections leaves a pair naming no server, which the older code
    # would read as a vendor with no key and no address.
    stranded = connection.execute(
        sa.text(
            "SELECT count(*) FROM organizations WHERE speech_to_text_provider = 'openai_compatible'"
        )
    ).scalar_one()
    if stranded:
        raise RuntimeError(
            f"Cannot downgrade: {stranded} organization(s) transcribe on a self-hosted "
            "server (speech_to_text_provider 'openai_compatible'), which the older code "
            "does not know. Choose another speech-to-text default for them first."
        )
    op.drop_constraint(
        op.f("ml_service_calls_service_connection_id_fkey"), "ml_service_calls", type_="foreignkey"
    )
    op.drop_index(op.f("ml_service_calls_service_connection_id_idx"), table_name="ml_service_calls")
    op.drop_column("ml_service_calls", "service_connection_id")
    op.drop_constraint(
        op.f("organizations_ck_organization_speech_service_needs_pair_check"),
        "organizations",
        type_="check",
    )
    op.drop_constraint(
        op.f("organizations_speech_to_text_service_id_fkey"), "organizations", type_="foreignkey"
    )
    op.drop_column("organizations", "speech_to_text_service_id")

    op.drop_constraint(
        op.f("service_connections_speech_response_format_check"),
        "service_connections",
        type_="check",
    )
    op.drop_column("service_connections", "response_format")
    op.execute(f"ALTER TABLE service_connections DROP CONSTRAINT {_KIND_CHECK}")
    op.execute(
        f"ALTER TABLE service_connections ADD CONSTRAINT {_KIND_CHECK} "
        "CHECK (kind IN ('embedding', 'ocr', 'document_parser'))"
    )
