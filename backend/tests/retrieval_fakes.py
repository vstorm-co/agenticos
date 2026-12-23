"""What stands in for the part of `RetrievalService` that decides which documents are read."""

from collections.abc import Mapping

from app.services.rag.document_lookup import Reading
from app.services.rag.filters import DocumentSelection


async def reads_everything(scopes: Mapping[str, object], **_asked: object) -> Reading:
    """A knowledge base nobody grouped files in: every collection, whole."""
    return Reading(selections=dict.fromkeys(scopes, DocumentSelection()))
