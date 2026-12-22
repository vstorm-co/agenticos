"""A name pattern reads which document a file is, and which edition - or nothing (#4304)."""

import re
import time

import pytest
from pydantic import ValidationError

from app.services.rag.edition_names import EditionPattern


def _pattern(template: str, order: str = "letters") -> EditionPattern:
    return EditionPattern.model_validate({"template": template, "order": order})


def _ranks(template: str, order: str, *names: str) -> list[tuple[int, ...] | None]:
    parsed = [_pattern(template, order).parse(name) for name in names]
    return [None if found is None else found.rank for found in parsed]


def test_a_name_is_read_into_its_document_and_edition() -> None:
    found = _pattern("{name} rev {edition}").parse("House rules REV c.pdf")
    assert found is not None
    assert (found.name, found.label) == ("House rules", "c")
    same = _pattern("{name} rev {edition}").parse("house_rules rev D.docx")
    assert same is not None and same.key == found.key and same.rank > found.rank


def test_a_title_may_change_and_a_number_may_not() -> None:
    pattern = _pattern("{number}{edition} {title}")
    old, new = pattern.parse("4711C House rules.pdf"), pattern.parse("4711D Rules of the house.pdf")
    other = pattern.parse("4712C House rules.pdf")
    assert old is not None and new is not None and other is not None
    assert old.key == new.key != other.key
    assert old.name == "4711 House rules"


@pytest.mark.parametrize(
    ("template", "filename", "name"),
    [
        ("{name} ({edition})", "House rules (B).pdf", "House rules"),
        ("{edition} - {name}", "B - House rules.pdf", "House rules"),
        ("{number}_{edition}_{title}", "4711_B_House rules.pdf", "4711 House rules"),
        ("{name} no {number} rev {edition}", "Menu no 12 rev B.pdf", "Menu no 12"),
        ("{name} rev {edition}.pdf", "House rules rev B.docx", "House rules"),
    ],
)
def test_a_document_is_named_after_the_file_without_its_edition(
    template: str, filename: str, name: str
) -> None:
    found = _pattern(template).parse(filename)
    assert found is not None and found.name == name


def test_z_comes_before_aa() -> None:
    a, z, aa = _ranks("{name} {edition}", "letters", "r a.pdf", "r Z.pdf", "r AA.pdf")
    assert a is not None and z is not None and aa is not None
    assert a < z < aa


def test_1_9_comes_before_1_10_with_and_without_an_ending() -> None:
    nine, ten, whole, zero = _ranks(
        "{name} v{edition}", "numbers", "r v1.9.pdf", "r v1.10", "r v2.pdf", "r v2.0.pdf"
    )
    assert nine is not None and ten is not None and whole is not None
    assert nine < ten < whole == zero


def test_dates_are_read_in_the_forms_people_write_and_2026_13_is_none() -> None:
    names = ("2025", "2026-01", "2026-01-31", "20260201", "28.02.2026", "2026-13", "31.02.2026")
    ranks = _ranks("{name} {edition}", "dates", *(f"Rules {name}.pdf" for name in names))
    assert ranks == [(2025,), (2026, 1), (2026, 1, 31), (2026, 2, 1), (2026, 2, 28), None, None]


@pytest.mark.parametrize(
    "filename",
    [
        "House rules.pdf",
        "House rules rev.pdf",
        "House rules rev 3.pdf",
        "rev C.pdf",
        "- rev C.pdf",
        "House rules rev Cfinal.pdf",
        "House rules rev C final.pdf",
        "",
    ],
)
def test_what_does_not_fit_is_not_guessed_at(filename: str) -> None:
    assert _pattern("{name} rev {edition}").parse(filename) is None


@pytest.mark.parametrize(
    ("template", "order", "says"),
    [
        ("{name}", "letters", "needs {edition}"),
        ("rev {edition}", "letters", "needs {name} or {number}"),
        ("{title} rev {edition}", "letters", "needs {name} or {number}"),
        ("{name} {name} {edition}", "letters", "only once"),
        ("{name} {version} {edition}", "letters", "{version}"),
        ("{name} rev {edition", "letters", "brace"),
        ("{name}{edition}", "letters", "between"),
        ("{edition}{title} {name}", "letters", "between"),
        ("{name}{title} {edition}", "letters", "between"),
        ("{number}{edition} {title}", "numbers", "between"),
        ("{edition}{number}", "dates", "between"),
    ],
)
def test_a_template_that_cannot_be_read_one_way_is_refused(
    template: str, order: str, says: str
) -> None:
    with pytest.raises(ValidationError, match=re.escape(says)) as refused:
        _pattern(template, order)
    assert not refused.value.errors()[0]["msg"].startswith("Value error")


def test_no_regular_expression_can_be_written_in_a_template() -> None:
    assert _pattern("(a+)+ {name} .* {edition}").parse("aaaa Rules x B.pdf") is None
    found = _pattern("(a+)+ {name} .* {edition}").parse("(a+)+ Rules .* B.pdf")
    assert found is not None and found.name == "(a+)+ Rules"


@pytest.mark.parametrize(
    ("template", "order"),
    [
        ("{name} {title} {number} {edition}", "numbers"),
        ("{name} {number} {title} {edition}", "letters"),
        ("{name}-{title}-{edition}", "dates"),
        ("{name}{number} {title} rev {edition}", "letters"),
    ],
)
@pytest.mark.parametrize("filler", ["1 ", "a ", "1-", "1", " rev ", "1.1 "])
def test_a_255_character_name_takes_under_10_ms(template: str, order: str, filler: str) -> None:
    pattern = _pattern(template, order)
    name = (filler * 255)[:254] + "!"
    pattern.parse("warm")
    assert min(_timed(pattern, name) for _ in range(5)) < 0.010


def _timed(pattern: EditionPattern, name: str) -> float:
    start = time.perf_counter()
    pattern.parse(name)
    return time.perf_counter() - start
