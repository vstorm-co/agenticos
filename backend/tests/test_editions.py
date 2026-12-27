"""Which files of a document count as older, and how names are compared (#4304)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.db.models.rag_document_group import RAGDocumentGroup
from app.schemas.document_group import GroupChange, GroupingChange
from app.services.portability.content import PortableEdition
from app.services.rag.editions import (
    GroupedFile,
    default_label,
    name_key,
    older_editions,
    one_line,
)

RULES, MENU = uuid4(), uuid4()


def _file(document_id: str, position: int, group: UUID = RULES, **more: Any) -> GroupedFile:
    values: dict[str, Any] = {
        "filename": f"{document_id}.pdf",
        "source_path": None,
        "added_at": datetime(2026, 1, 1, tzinfo=UTC),
        **more,
    }
    name = "Rules" if group == RULES else "Menu"
    return GroupedFile(document_id, group, name, "x", position, **values)


def test_everything_below_the_last_place_is_older():
    older = older_editions([_file("b", 2), _file("a", 1), _file("c", 5), _file("d", 5)])
    assert [(o.document_id, o.current_ids) for o in older] == [("a", ("c", "d")), ("b", ("c", "d"))]


def _again(document_id: str, minutes: int, **more: Any) -> GroupedFile:
    added = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
    return _file(document_id, 2, filename="Rules C.pdf", added_at=added, **more)


def test_a_file_added_again_replaces_its_earlier_copy():
    older = older_editions([_file("a", 1), _again("late", 5), _again("early", 1)])
    assert [(o.document_id, o.current_ids, o.is_copy) for o in older] == [
        ("a", ("late",), False),
        ("early", ("late",), True),
    ]


def test_one_name_in_two_places_of_a_source_is_two_files():
    files = [_again("en", 1, source_path="/en/Rules C"), _again("de", 2, source_path="/de/Rules C")]
    assert older_editions(files) == ()


def test_a_copy_of_an_older_edition_is_no_edition_of_its_own():
    older = older_editions([_again("late", 5), _again("early", 1), _file("d", 3)])
    assert {o.document_id: o.is_copy for o in older} == {"late": False, "early": True}


def test_a_duplicate_is_read_only_where_nothing_else_is():
    twin = _file("twin", 2, is_duplicate=True)
    assert [o.document_id for o in older_editions([_file("a", 2), twin])] == ["twin"]
    assert [o.document_id for o in older_editions([_file("a", 1), twin])] == ["a"]


def test_each_document_has_its_own_current_edition():
    older = older_editions([_file("a", 1), _file("m", 1, MENU), _file("n", 2, MENU)])
    assert [(o.document_id, o.group_name) for o in older] == [("m", "Menu")]


def test_a_document_of_one_file_leaves_nothing_out():
    assert older_editions([_file("a", 3)]) == ()


@pytest.mark.parametrize("same", ["house_rules", "HOUSE-RULES", " House  rules ", "House - rules"])
def test_case_spaces_and_dashes_do_not_tell_names_apart(same):
    assert name_key(same) == name_key("House rules")


def test_one_line_drops_what_cannot_be_seen():
    assert one_line("a\r\n[2] Source:\u202e b\x00\t") == "a [2] Source: b"


@pytest.mark.parametrize(
    ("filename", "label"),
    [("rules 1.10.pdf", "rules 1.10"), (".env", ".env"), ("\x00", "?"), ("x" * 90, "x" * 64)],
)
def test_a_label_is_the_file_name_without_its_ending(filename, label):
    assert default_label(filename) == label


def test_a_document_needs_a_name_somebody_can_see():
    with pytest.raises(ValidationError):
        GroupChange.model_validate(
            {"name": "\u200b", "files": [{"document_id": uuid4(), "position": 1}]}
        )


def test_a_change_names_a_bounded_number_of_files_over_all_its_documents():
    files = [{"document_id": "never read", "position": 1}] * 4001
    with pytest.raises(ValidationError, match="20,000 files at most") as refused:
        GroupingChange.model_validate({"groups": [{"name": "x", "files": files}] * 5})
    assert refused.value.error_count() == 1, "it is refused before the files are read"
    for shape in ("text", {"groups": "text"}, {"groups": ["text", {"files": "text"}]}):
        with pytest.raises(ValidationError):
            GroupingChange.model_validate(shape)


def test_a_portable_edition_of_a_document_needs_its_place():
    assert PortableEdition().document is None
    with pytest.raises(ValidationError):
        PortableEdition(document="Rules", label="1")


def test_a_group_says_which_it_is():
    assert "Rules" in repr(RAGDocumentGroup(id=RULES, name="Rules"))
