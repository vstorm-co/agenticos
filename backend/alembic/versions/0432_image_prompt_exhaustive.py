"""Give knowledge bases that kept the old default image prompt the new one.

The built-in prompt for describing a document's pictures asked for a concise
description; it now asks for every detail a picture shows. A knowledge base
stores its prompt as text, so one that never changed it would keep the old
words until somebody chose "Use the standard prompt". Only a prompt equal to the
old default is replaced; one somebody wrote stays. Documents keep the
configuration they were read with: that is a record, not a setting.

Both texts are frozen here, so a later change to the built-in prompt does not
change what this revision did.

Revision ID: 0432_image_prompt_exhaustive
Revises: 0431_node_attempt_stand_in
Create Date: 2026-12-11
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0432_image_prompt_exhaustive"
down_revision: str = "0431_node_attempt_stand_in"
branch_labels: None = None
depends_on: None = None

OLD_PROMPT = (
    "Describe this image in detail. Focus on any text, data, charts, diagrams, or "
    "visual information that would be useful for document search and retrieval. Be "
    "concise but comprehensive."
)

NEW_PROMPT = (
    "Describe this image for a search index, so that someone who cannot see it "
    "learns everything it shows. Describe every detail you can see, and leave "
    "nothing out because it looks minor.\n1. Say what kind of image it is (photo, "
    "chart, table, diagram, schematic, screenshot, map, drawing, logo) and what it "
    "shows as a whole.\n2. Transcribe all visible text exactly as written, in its "
    "original language: titles, labels, legends, axis names and ticks, units, "
    "numbers, footnotes, codes, part numbers and the text of screenshots.\n3. For a "
    "chart or table, give every value you can read with its label and unit, then "
    "the trends, highest and lowest values it shows. Write a table row by row as "
    "column: value pairs separated by semicolons.\n4. For a diagram, schematic or "
    "flow, name every element and say how the elements connect: what leads to what,"
    " in which direction, and with which label or value.\n5. For a photo or drawing,"
    " describe the objects, people, setting, positions, colours, quantities and any"
    " visible condition or defect.\nWrite only what is visible. Where something "
    "cannot be read, say so instead of guessing. Put the most important information"
    " first and keep the rest dense, within 4,000 characters, because a longer "
    "description is cut at its end. Start directly with the description, without a "
    "preamble or a comment on image quality unless it hides content. Write plain "
    "sentences without Markdown, headings or lists: the description is stored as "
    "one line of text. Write in the language of the text in the image, or in "
    "English when it has none."
)

_SWAP = sa.text(
    "UPDATE knowledge_bases "
    "SET ingestion_config = jsonb_set(ingestion_config, '{image_description,prompt}', "
    "to_jsonb(CAST(:to AS text))) "
    "WHERE ingestion_config -> 'image_description' ->> 'prompt' = :from"
)


def upgrade() -> None:
    op.get_bind().execute(_SWAP, {"from": OLD_PROMPT, "to": NEW_PROMPT})


def downgrade() -> None:
    op.get_bind().execute(_SWAP, {"from": NEW_PROMPT, "to": OLD_PROMPT})
