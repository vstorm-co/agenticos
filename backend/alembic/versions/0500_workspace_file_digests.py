"""Keep a sha256 of each stored file beside the document, for reads by path."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0500_workspace_file_digests"
down_revision = "0499_artifact_files"
branch_labels = None
depends_on = None

# Mirrors `StateBackend.read_bytes`: text lines joined by a newline and encoded as
# UTF-8; base64 chunks joined, then decoded only when Python's strict decoder
# would accept them. A file it cannot decode gets a null digest.
_DIGEST_FUNCTION = r"""
CREATE FUNCTION pg_temp.workspace_file_digest(entry jsonb) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    joined text;
BEGIN
    IF entry->>'encoding' = 'base64' THEN
        SELECT coalesce(string_agg(chunk, '' ORDER BY position), '')
          INTO joined
          FROM jsonb_array_elements_text(entry->'content') WITH ORDINALITY AS c(chunk, position);
        IF joined !~ '^([A-Za-z0-9+/]{4})*([A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$' THEN
            RETURN NULL;
        END IF;
        RETURN encode(sha256(decode(joined, 'base64')), 'hex');
    END IF;
    SELECT coalesce(string_agg(line, E'\n' ORDER BY position), '')
      INTO joined
      FROM jsonb_array_elements_text(entry->'content') WITH ORDINALITY AS l(line, position);
    RETURN encode(sha256(convert_to(joined, 'UTF8')), 'hex');
EXCEPTION WHEN others THEN
    RETURN NULL;
END
$$
"""


def upgrade() -> None:
    op.add_column(
        "agent_workspaces",
        sa.Column("file_digests", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.execute(_DIGEST_FUNCTION)
    op.execute(
        """
        UPDATE agent_workspaces
           SET file_digests = coalesce(
                   (SELECT jsonb_object_agg(path, pg_temp.workspace_file_digest(entry))
                      FROM jsonb_each(files) AS f(path, entry)),
                   '{}'::jsonb)
         WHERE jsonb_typeof(files) = 'object'
        """
    )
    op.execute("DROP FUNCTION pg_temp.workspace_file_digest(jsonb)")


def downgrade() -> None:
    op.drop_column("agent_workspaces", "file_digests")
