"""Vision and Markdown document parsers, and who reads a chat attachment (#3986).

A `document_parser` service connection was a Docling Serve and nothing else. It may
now also be a vision model behind an OpenAI-compatible API (`openai_vision`) - which
needs the model it asks, so the row gets a `model` column, required for that provider
and null for every other - or any server answering the Markdown contract
(`markdown_http`).

A collection named its Docling connection as `docling_connection_id` inside its stored
ingestion configuration, on `knowledge_bases` and on each `rag_documents` row. The key
is renamed to `parser_connection_id` in both, since three parsers now name one: the
configuration model forbids unknown keys, so a row left with the old one would no
longer load.

A chat attachment was read by PyMuPDF and nothing else. An organization now chooses
its reader (`attachment_reader`: `builtin`, `connection` or `none`, and the
connection), and a chat file records which reader its text is about and where that
read stands (`read_by`, `read_status`, `read_error`), with the organization it was
uploaded in. Every existing file was read by the built-in reader already, so it is
`ready`; `read_by` stays null for those rows, which a turn treats as "read again if
this agent reads with something else".

Revision ID: 0429_document_parser_readers
Revises: 0428_workflow_input_notices
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0429_document_parser_readers"
down_revision: str = "0428_workflow_input_notices"
branch_labels: None = None
depends_on: None = None

_RENAME = """
UPDATE {table}
SET ingestion_config = (ingestion_config - '{old}')
    || jsonb_build_object('{new}', ingestion_config -> '{old}')
WHERE ingestion_config ? '{old}'
"""


def _rename_key(old: str, new: str) -> None:
    for table in ("knowledge_bases", "rag_documents"):
        op.execute(_RENAME.format(table=table, old=old, new=new))


def upgrade() -> None:
    op.add_column("service_connections", sa.Column("model", sa.String(length=128), nullable=True))
    op.create_check_constraint(
        "vision_model", "service_connections", "(provider = 'openai_vision') = (model IS NOT NULL)"
    )

    op.add_column(
        "organizations",
        sa.Column(
            "attachment_reader", sa.String(length=16), nullable=False, server_default="builtin"
        ),
    )
    op.add_column(
        "organizations",
        sa.Column("attachment_reader_connection_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("organizations_attachment_reader_connection_id_fkey"),
        "organizations",
        "service_connections",
        ["attachment_reader_connection_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "attachment_reader",
        "organizations",
        "attachment_reader IN ('builtin', 'connection', 'none')",
    )

    op.add_column(
        "chat_files", sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("chat_files_organization_id_fkey"),
        "chat_files",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "chat_files",
        sa.Column("read_status", sa.String(length=16), nullable=False, server_default="ready"),
    )
    op.add_column("chat_files", sa.Column("read_by", sa.String(length=64), nullable=True))
    op.add_column("chat_files", sa.Column("read_error", sa.String(length=500), nullable=True))
    op.add_column("chat_files", sa.Column("read_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_check_constraint(
        "read_status", "chat_files", "read_status IN ('ready', 'pending', 'failed', 'unread')"
    )

    _rename_key("docling_connection_id", "parser_connection_id")


def downgrade() -> None:
    # A collection on a parser the older code does not know cannot load there:
    # it goes back to PyMuPDF, the default, rather than being left unreadable.
    for table in ("knowledge_bases", "rag_documents"):
        op.execute(
            f"""
            UPDATE {table}
            SET ingestion_config = (ingestion_config - 'parser_connection_id' - 'vision_prompt')
                || '{{"pdf_parser": "pymupdf"}}'::jsonb
            WHERE ingestion_config ->> 'pdf_parser' IN ('openai_vision', 'markdown_http')
            """
        )
        op.execute(
            f"UPDATE {table} SET ingestion_config = ingestion_config - 'vision_prompt' "
            "WHERE ingestion_config ? 'vision_prompt'"
        )
    _rename_key("parser_connection_id", "docling_connection_id")

    op.drop_constraint(op.f("chat_files_read_status_check"), "chat_files", type_="check")
    op.drop_column("chat_files", "read_id")
    op.drop_column("chat_files", "read_error")
    op.drop_column("chat_files", "read_by")
    op.drop_column("chat_files", "read_status")
    op.drop_constraint(op.f("chat_files_organization_id_fkey"), "chat_files", type_="foreignkey")
    op.drop_column("chat_files", "organization_id")

    op.drop_constraint(
        op.f("organizations_attachment_reader_check"), "organizations", type_="check"
    )
    op.drop_constraint(
        op.f("organizations_attachment_reader_connection_id_fkey"),
        "organizations",
        type_="foreignkey",
    )
    op.drop_column("organizations", "attachment_reader_connection_id")
    op.drop_column("organizations", "attachment_reader")

    op.execute(
        "DELETE FROM service_connections WHERE provider IN ('openai_vision', 'markdown_http')"
    )
    op.drop_constraint(
        op.f("service_connections_vision_model_check"), "service_connections", type_="check"
    )
    op.drop_column("service_connections", "model")
