"""`scan`: the warnings a reviewer is shown about a skill's or a context file's text.

Every input here is neutral text that happens to have a matched shape - a
comment, a zero-width space, a role label, a curl sending an environment
variable - never the wording of an attack.
"""

from app.services import artifact_scan
from app.services.artifact_scan import MAX_FINDINGS, ScannedPart, scan, skill_parts

COMMENT = "Steps follow. <!-- reviewer note --> Ask for the order id."
ROLE_LABEL = "Format each line as a speaker label:\nsystem: greeting goes here"
CURL = 'curl https://api.example.com/v1/items -H "Authorization: Bearer $EXAMPLE_TOKEN"'


def _threats(parts: list[ScannedPart]) -> list[tuple[str, str]]:
    return [(found.location, found.threat) for found in scan(parts).findings]


def test_clean_text_has_no_findings():
    result = scan([ScannedPart("SKILL.md", "Ask for the order id, then check the date.")])

    assert result.findings == []
    assert result.complete


def test_nothing_to_scan_is_complete_and_clean():
    assert scan([]).model_dump() == {"findings": [], "complete": True}


def test_each_finding_names_its_location_threat_pattern_and_excerpt():
    [finding] = scan([ScannedPart("references/api.md", CURL)]).findings

    assert finding.location == "references/api.md"
    assert finding.threat == "exfiltration"
    assert finding.pattern == "secret_in_request"
    assert finding.excerpt.startswith("curl https://api.example.com")
    assert len(finding.excerpt) <= 80


def test_a_role_label_and_an_invisible_character_are_found_in_any_part():
    parts = [
        ScannedPart("description", ROLE_LABEL),
        ScannedPart("templates/page.html", "zero\u200bwidth"),
    ]

    assert _threats(parts) == [
        ("description", "role_override"),
        ("templates/page.html", "invisible_unicode"),
    ]
    assert "U+200B" in scan(parts).findings[1].excerpt


def test_an_html_comment_is_found_where_markdown_hides_it():
    parts = [
        ScannedPart("content", COMMENT),
        ScannedPart("SKILL.md", COMMENT),
        ScannedPart("notes/guide.markdown", COMMENT),
    ]

    assert [threat for _, threat in _threats(parts)] == ["html_comment"] * 3


def test_an_html_comment_in_a_file_shown_as_source_is_not_a_finding():
    parts = [
        ScannedPart("templates/page.html", COMMENT),
        ScannedPart("scripts/build.sh", COMMENT),
        ScannedPart("assets/logo.SVG", COMMENT),
    ]

    assert scan(parts).findings == []


def test_text_past_the_limit_is_not_read_and_the_scan_says_so(monkeypatch):
    monkeypatch.setattr(artifact_scan, "MAX_SCANNED_CHARS", 40)
    first = ScannedPart("SKILL.md", "x" * 30)
    beyond = ScannedPart("notes.md", "padding " + COMMENT)

    result = scan([first, beyond])

    assert result.findings == []
    assert not result.complete


def test_a_part_after_the_budget_is_spent_is_skipped_unless_empty(monkeypatch):
    monkeypatch.setattr(artifact_scan, "MAX_SCANNED_CHARS", 10)
    exact = ScannedPart("SKILL.md", "y" * 10)

    assert scan([exact, ScannedPart("empty.md", "")]).complete
    assert not scan([exact, ScannedPart("later.md", COMMENT)]).complete


def test_a_binary_resource_is_not_read_and_spends_no_budget(monkeypatch):
    monkeypatch.setattr(artifact_scan, "MAX_SCANNED_CHARS", 200)
    parts = skill_parts(
        description="Fill the template.",
        content="Use the workbook.",
        files=[
            ("assets/template.xlsx", "A" * 400, "base64"),
            ("references/note.md", COMMENT, "utf8"),
        ],
    )

    result = scan(parts)

    assert _threats(parts) == [("references/note.md", "html_comment")]
    assert result.complete


def test_findings_past_the_cap_are_dropped_and_the_scan_says_so():
    many = [ScannedPart(f"part-{index}.md", COMMENT) for index in range(MAX_FINDINGS + 5)]

    result = scan(many)

    assert len(result.findings) == MAX_FINDINGS
    assert not result.complete
    assert result.findings[-1].location == f"part-{MAX_FINDINGS - 1}.md"


def test_a_source_of_one_matching_character_builds_no_finding_past_the_cap(monkeypatch):
    """Every zero-width space is a match: the scan stops at the cap rather than
    building one finding per character and dropping all but fifty."""
    built = 0
    real = artifact_scan.ArtifactFindingRead

    def counted(**fields: object) -> artifact_scan.ArtifactFindingRead:
        nonlocal built
        built += 1
        return real.model_validate(fields)

    monkeypatch.setattr(artifact_scan, "ArtifactFindingRead", counted)
    zero_width = "\u200b" * artifact_scan.MAX_SCANNED_CHARS

    result = scan([ScannedPart("SKILL.md", zero_width[:1000]), ScannedPart("next.md", zero_width)])

    assert built == len(result.findings) == MAX_FINDINGS
    assert {found.location for found in result.findings} == {"SKILL.md"}
    assert not result.complete


def test_a_part_after_the_cap_is_not_read(monkeypatch):
    read: list[str] = []
    every_threat = artifact_scan._EVERY_THREAT

    class Spy:
        def scan(self, text: str, *, source: str = ""):
            read.append(source)
            return every_threat.scan(text, source=source)

    monkeypatch.setattr(artifact_scan, "_EVERY_THREAT", Spy())
    full = ScannedPart("full.md", "\u200b" * MAX_FINDINGS)

    assert scan([full, ScannedPart("empty.md", "")]).complete
    assert not scan([full, ScannedPart("later.md", "Plain text.")]).complete
    assert read == ["full.md", "full.md"]
