"""Warn the person reviewing a skill or a context file of text that looks like an attack.

The harness's `ArtifactScanner` matches the patterns of prompt injection,
credential exfiltration and text a reader cannot see. Here it reads a source
where a person decides what agents will load - a skill package being imported,
a skill or context file being edited, a change an agent proposed - and its
findings go to that person alone.

**A warning, never a gate.** The match is a pattern, so legitimate text trips it
(an API how-to sending `$API_KEY` with curl, a page quoting an attack to explain
it) and paraphrased attacks pass. Nothing is refused, withheld, stored or
lowered: the source keeps the authority `instruction_authority` gives it, and
the findings are computed again on every read, so they leave with the text.

**HTML comments only in Markdown.** A comment is a threat because a Markdown
renderer hides it. A template or script shipped as a skill file is shown as
source, where a comment is in plain view, and the skills the platform ships
carry them in every HTML template.

**Bounded while matching.** The harness's `ArtifactScanner.scan` builds every match
in a text before returning, so `_Matcher` repeats its normalization and stops at
the findings still allowed. `tests/test_artifact_scan.py` checks the two agree on
the same text, so a harness upgrade that changes how it matches fails there.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from pydantic_ai_harness import ArtifactScanner
from pydantic_ai_harness._unicode_fold import adds_past, fold
from pydantic_ai_harness.artifact_scanning._scanner import (
    _FLAG_EMOJI_TAGS,
    ArtifactFinding,
    _excerpt,
)

from app.core.blocking import run_blocking
from app.core.skill_files import ResourceEncoding
from app.schemas.artifact_scan import ArtifactFindingRead, ArtifactScanRead

MAX_SCANNED_BYTES = 256 * 1024
"""How much of a source one scan reads, in UTF-8 bytes across its parts, so a large skill keeps
its page fast. A part is cut on a character boundary."""

MAX_FINDINGS = 50
"""How many findings one scan returns; past this a reviewer has seen what kind of text it is.

The scan stops at the cap: no finding past it is built and no later part is read,
so a source made of one matching character costs fifty findings, not one per character.
"""

_MARKDOWN_SUFFIXES = frozenset({"", ".md", ".markdown", ".mdx"})


class _Matcher(ArtifactScanner):
    """`ArtifactScanner` that builds at most `limit` findings."""

    def matches(self, content: str, *, limit: int) -> tuple[list[ArtifactFinding], bool]:
        """The first `limit` findings in harness order, and whether that was every match.

        Text the harness would refuse to normalize, because NFKC lengthens it too far, was
        not matched at all: no findings, and not every match.
        """
        raw = content.removeprefix("\ufeff")
        if adds_past(raw, self.max_added_chars):
            return [], False
        visible = _FLAG_EMOJI_TAGS.sub("", raw)
        normalized = fold(raw)
        found: list[ArtifactFinding] = []
        for name, threat, pattern in self._compiled:
            text = visible if threat == "invisible_unicode" else normalized
            for match in pattern.finditer(text):
                if len(found) == limit:
                    return found, False
                found.append(
                    ArtifactFinding(threat=threat, pattern=name, excerpt=_excerpt(match.group()))
                )
        return found, True


_EVERY_THREAT = _Matcher()
_NO_COMMENTS = _Matcher(threats=["injection", "role_override", "exfiltration", "invisible_unicode"])


@dataclass(frozen=True)
class ScannedPart:
    """One piece of a source: a field, or a file within a skill.

    Attributes:
        location: A field name such as `description`, or a path such as `SKILL.md`.
        text: The text as stored.
        markdown: Whether a renderer hides an HTML comment in it. `None` reads it from
            the location's suffix, where a field name has none and counts as Markdown.
    """

    location: str
    text: str
    markdown: bool | None = None

    @property
    def hides_comments(self) -> bool:
        if self.markdown is not None:
            return self.markdown
        return PurePosixPath(self.location).suffix.lower() in _MARKDOWN_SUFFIXES


def skill_parts(
    *, description: str, content: str, files: Iterable[tuple[str, str, ResourceEncoding]]
) -> list[ScannedPart]:
    """A skill as its reviewer reads it: description, body as `SKILL.md`, then its text files.

    The files go in path order, the order the import preview lists them, so the same
    files spend the budget the same way wherever the skill is read. A base64 file is
    binary - an image, a workbook - and is not read.
    """
    return [
        ScannedPart("description", description),
        ScannedPart("SKILL.md", content),
        *(
            ScannedPart(name, text)
            for name, text, encoding in sorted(files, key=lambda file: file[0])
            if encoding == "utf8"
        ),
    ]


def is_markdown(file_format: str) -> bool:
    """Whether a context file's `format` hint, such as `md` or `txt`, names Markdown."""
    return f".{file_format.lower()}" in _MARKDOWN_SUFFIXES


def _within(text: str, budget: int) -> tuple[str, int]:
    """The longest start of `text` that fits `budget` UTF-8 bytes, and the bytes it takes."""
    data = text.encode("utf-8", "surrogatepass")
    if len(data) <= budget:
        return text, len(data)
    end = budget
    while end > 0 and data[end] & 0xC0 == 0x80:
        end -= 1
    return data[:end].decode("utf-8", "surrogatepass"), end


def scan(parts: Iterable[ScannedPart]) -> ArtifactScanRead:
    """What the parts' text matches, in the order given, within the limits above."""
    findings: list[ArtifactFindingRead] = []
    budget = MAX_SCANNED_BYTES
    complete = True
    for part in parts:
        if budget <= 0 or len(findings) == MAX_FINDINGS:
            complete = complete and not part.text
            continue
        text, used = _within(part.text, budget)
        complete = complete and len(text) == len(part.text)
        budget -= used
        scanner = _EVERY_THREAT if part.hides_comments else _NO_COMMENTS
        found, every = scanner.matches(text, limit=MAX_FINDINGS - len(findings))
        complete = complete and every
        findings.extend(
            ArtifactFindingRead(
                location=part.location,
                threat=finding.threat,
                pattern=finding.pattern,
                excerpt=finding.excerpt,
            )
            for finding in found
        )
    return ArtifactScanRead(findings=findings, complete=complete)


async def scan_off_loop(parts: Iterable[ScannedPart]) -> ArtifactScanRead:
    """`scan` on the blocking pool, so a large source does not stall every other request.

    The parts are read here first: a scan runs on another thread, and a lazily
    loaded relationship must be reached on the loop that owns its session.
    """
    return await run_blocking(scan, list(parts))
