"""A name pattern reads which document a file is, and which edition - or nothing (#4304)."""

import re
import time

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestError
from app.services.rag.edition_names import EditionPattern, PatternReader


def _pattern(template: str, order: str = "letters") -> EditionPattern:
    return EditionPattern.model_validate({"template": template, "order": order})


def _ranks(template: str, order: str, *names: str) -> list[tuple[int, ...] | None]:
    parsed = [_pattern(template, order).parse(name) for name in names]
    return [None if found is None else found.rank for found in parsed]


def test_a_name_is_read_into_its_document_and_edition() -> None:
    found = _pattern("{name} rev {version}").parse("House rules REV c.pdf")
    assert found is not None
    assert (found.name, found.label) == ("House rules", "c")
    same = _pattern("{name} rev {version}").parse("house_rules rev D.docx")
    assert same is not None and same.key == found.key and same.rank > found.rank


def test_any_text_may_change_and_a_number_may_not() -> None:
    pattern = _pattern("{number}{version} {any}")
    old, new = pattern.parse("4711C House rules.pdf"), pattern.parse("4711D Rules of the house.pdf")
    other = pattern.parse("4712C House rules.pdf")
    assert old is not None and new is not None and other is not None
    assert old.key == new.key != other.key
    assert old.name == "4711 House rules"


@pytest.mark.parametrize(
    ("template", "filename", "name"),
    [
        ("{name} ({version})", "House rules (B).pdf", "House rules"),
        ("{version} - {name}", "B - House rules.pdf", "House rules"),
        ("{number}_{version}_{any}", "4711_B_House rules.pdf", "4711 House rules"),
        ("{name} no {number} rev {version}", "Menu no 12 rev B.pdf", "Menu no 12"),
        ("{name} rev {version}.pdf", "House rules rev B.docx", "House rules"),
    ],
)
def test_a_document_is_named_after_the_file_without_its_edition(
    template: str, filename: str, name: str
) -> None:
    found = _pattern(template).parse(filename)
    assert found is not None and found.name == name


def test_z_comes_before_aa() -> None:
    a, z, aa = _ranks("{name} {version}", "letters", "r a.pdf", "r Z.pdf", "r AA.pdf")
    assert a is not None and z is not None and aa is not None
    assert a < z < aa


def test_1_9_comes_before_1_10_with_and_without_an_ending() -> None:
    nine, ten, whole, zero = _ranks(
        "{name} v{version}", "numbers", "r v1.9.pdf", "r v1.10", "r v2.pdf", "r v2.0.pdf"
    )
    assert nine is not None and ten is not None and whole is not None
    assert nine < ten < whole == zero


def test_dates_are_read_in_the_forms_people_write_and_2026_13_is_none() -> None:
    names = ("2025", "2026-01", "2026-01-31", "20260201", "28.02.2026", "2026-13", "31.02.2026")
    ranks = _ranks("{name} {version}", "dates", *(f"Rules {name}.pdf" for name in names))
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
    assert _pattern("{name} rev {version}").parse(filename) is None


@pytest.mark.parametrize(
    ("template", "order", "says"),
    [
        ("{name}", "letters", "needs {version}"),
        ("rev {version}", "letters", "needs {name} or {number}"),
        ("{any} rev {version}", "letters", "needs {name} or {number}"),
        ("{name} {name} {version}", "letters", "only once"),
        ("{name} {version} {version}", "letters", "{version}"),
        ("{name} rev {edition", "letters", "brace"),
        ("{name} {rev} {version}", "letters", "{rev} is not a field"),
        ("{name}{version}", "letters", "between"),
        ("{version}{any} {name}", "letters", "between"),
        ("{name}{any} {version}", "letters", "between"),
        ("{number}{version} {any}", "numbers", "between"),
        ("{version}{number}", "dates", "between"),
    ],
)
def test_a_template_that_cannot_be_read_one_way_is_refused(
    template: str, order: str, says: str
) -> None:
    with pytest.raises(ValidationError, match=re.escape(says)) as refused:
        _pattern(template, order)
    assert not refused.value.errors()[0]["msg"].startswith("Value error")


def test_no_regular_expression_can_be_written_in_a_template() -> None:
    assert _pattern("(a+)+ {name} .* {version}").parse("aaaa Rules x B.pdf") is None
    found = _pattern("(a+)+ {name} .* {version}").parse("(a+)+ Rules .* B.pdf")
    assert found is not None and found.name == "(a+)+ Rules"


@pytest.mark.parametrize(
    ("template", "order"),
    [
        ("{name} {any} {number} {version}", "numbers"),
        ("{name} {number} {any} {version}", "letters"),
        ("{name}-{any}-{version}", "dates"),
        ("{name}{number} {any} rev {version}", "letters"),
    ],
)
@pytest.mark.parametrize("filler", ["1 ", "a ", "1-", "1", " rev ", "1.1 "])
def test_a_255_character_name_takes_under_10_ms(template: str, order: str, filler: str) -> None:
    pattern = _pattern(template, order)
    name = (filler * 255)[:254] + "!"
    pattern.parse("warm")
    assert min(_timed(pattern, name) for _ in range(5)) < 0.010


def _regex(template: str, order: str = "letters") -> EditionPattern:
    return EditionPattern.model_validate({"kind": "regex", "template": template, "order": order})


def test_a_regular_expression_says_it_with_named_groups() -> None:
    pattern = _regex(r"(?:DRAFT )?(?P<name>.+?)[ _-]*v(?P<version>[\d.]+)(?: \(.*\))?", "numbers")
    old, new = (
        pattern.parse("House rules v1.9.pdf"),
        pattern.parse("DRAFT house_rules_v1.10 (x).pdf"),
    )
    assert old is not None and new is not None
    assert old.key == new.key and old.rank < new.rank
    assert (old.name, old.label) == ("House rules", "1.9")
    assert pattern.parse("House rules.pdf") is None


def test_a_number_alone_says_which_document_it_is_where_the_name_is_optional() -> None:
    pattern = _regex(r"(?:(?P<name>[A-Z]+)-)?(?P<number>\d+)-(?P<version>[A-Z])")
    bare, named = pattern.parse("123-A.pdf"), pattern.parse("HR-123-A.pdf")
    assert bare is not None and named is not None
    assert (bare.name, named.name) == ("123", "HR 123")
    assert bare.key != named.key


def test_counts_as_file_names_need_them_are_no_problem() -> None:
    pattern = _regex(r"(?P<name>.{1,120}) (?P<version>\d{4}-\d{2}-\d{2})", "dates")
    found = pattern.parse("House rules 2026-03-31.pdf")
    assert found is not None and found.rank == (2026, 3, 31)


def test_the_case_of_a_number_with_letters_in_it_does_not_matter() -> None:
    pattern = _regex(r"(?P<number>[A-Z]+\d+)-(?P<version>[A-Z])")
    old, new = pattern.parse("AB12-A.pdf"), pattern.parse("ab12-b.pdf")
    assert old is not None and new is not None and old.key == new.key


def test_a_version_that_is_not_of_the_order_or_a_document_without_a_name_does_not_fit() -> None:
    assert _regex(r"(?P<name>.+) (?P<version>.+)").parse("Rules 12.pdf") is None
    assert _regex(r"(?P<number>\d+)?x(?P<version>[a-z])").parse("xb.pdf") is None


@pytest.mark.parametrize(
    ("template", "says"),
    [
        ("(?P<name>", "not a valid regular expression"),
        ("(?P<name>.+)", "(?P<version>...)"),
        ("(?P<version>.+)", "to tell documents apart"),
        ("(?P<name>.+) (?P<rev>.+) (?P<version>.+)", "'rev' is not a group"),
        ("(?:ab|cd){99999999}(?P<name>.+) (?P<version>.)", "too often"),
        ("(?:abc){99999999,}(?P<name>.+) (?P<version>.)", "too often"),
        ("(?:(?:(?:ab){99}){99}){99}(?P<name>.+) (?P<version>.)", "too often"),
        ("(?x)(?:abc){9999 9999}(?P<name>.+) (?P<version>.)", "too often"),
    ],
)
def test_an_expression_that_says_too_little_is_refused(template: str, says: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(says)):
        _regex(template)


def test_a_slow_expression_is_refused_and_does_not_hang() -> None:
    reader = PatternReader([_regex(r"(?P<name>(?:a|aa)+)(?P<version>b)")])
    started = time.perf_counter()
    with pytest.raises(BadRequestError) as refused:
        reader.parse("a" * 60 + "cb.pdf")
    assert time.perf_counter() - started < 1
    assert "patterns.0" in str(refused.value.details)


def test_the_first_pattern_that_fits_decides_and_two_never_share_a_document() -> None:
    letters = _pattern("{name} rev {version}").model_copy(update={"automatic": True})
    reader = PatternReader([letters, _pattern("{name} v{version}", "numbers")])
    a, b = reader.parse("Rules rev B.pdf"), reader.parse("Rules v2.pdf")
    assert a is not None and b is not None and a.key != b.key
    assert reader.automatic("Rules rev B.pdf") and not reader.automatic("Rules v2.pdf")
    assert reader.parse("Rules.pdf") is None and not reader.automatic("Rules.pdf")


def _timed(pattern: EditionPattern, name: str) -> float:
    start = time.perf_counter()
    pattern.parse(name)
    return time.perf_counter() - start
