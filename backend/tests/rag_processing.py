"""Run a parsed document through the processor, past the parser."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.services.rag.documents import DocumentProcessor
from app.services.rag.models import Document


async def process(processor: DocumentProcessor, document: Document) -> Document:
    """What `process_file` makes of `document`, as if the collection's parser had read it."""
    with patch.object(processor.pdf_parser, "parse", AsyncMock(return_value=document)):
        return await processor.process_file(Path(f"a.{document.metadata.filetype}"))
