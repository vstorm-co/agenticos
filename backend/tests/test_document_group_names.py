"""What a document made of several files may be called."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.db.models.rag_document_group import RAGDocumentGroup
from app.schemas.document_group import GroupChange

FILES = [{"document_id": uuid4(), "position": 1}]


def test_a_name_nobody_can_see_is_refused() -> None:
    group = GroupChange.model_validate({"name": " House \n rules ", "files": FILES})
    assert group.name == "House rules"
    with pytest.raises(ValidationError, match="at least one visible character"):
        GroupChange.model_validate({"name": " \u200b ", "files": FILES})


def test_a_document_is_recognised_in_a_log() -> None:
    assert "House rules" in repr(RAGDocumentGroup(name="House rules"))
