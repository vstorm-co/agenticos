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
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from pydantic_ai_harness import ArtifactScanner

from app.core.blocking import run_blocking
from app.core.skill_files import ResourceEncoding
from app.schemas.artifact_scan import ArtifactFindingRead, ArtifactScanRead

MAX_SCANNED_CHARS = 256 * 1024
"""How much of a source one scan reads, across its parts, so a large skill keeps its page fast."""

MAX_FINDINGS = 50
"""How many findings one scan returns; past this a reviewer has seen what kind of text it is.

The scan stops at the cap: no finding past it is built and no later part is read,
so a source made of one matching character costs fifty findings, not one per character.
"""

_MARKDOWN_SUFFIXES = frozenset({"", ".md", ".markdown", ".mdx"})

_EVERY_THREAT = ArtifactScanner()
_NO_COMMENTS = ArtifactScanner(
    threats=["injection", "role_override", "exfiltration", "invisible_unicode"]
)


@dataclass(frozen=True)
class ScannedPart:
    """One piece of a source: a field, or a file within a skill.

    Attributes:
        location: A field name such as `description`, or a path such as `SKILL.md`.
        text: The text as stored.
    """

    location: str
    text: str


def skill_parts(
    *, description: str, content: str, files: Iterable[tuple[str, str, ResourceEncoding]]
) -> list[ScannedPart]:
    """A skill as its reviewer reads it: description, body as `SKILL.md`, then its text files.

    A base64 file is binary - an image, a workbook - and is not read.
    """
    return [
        ScannedPart("description", description),
        ScannedPart("SKILL.md", content),
        *(ScannedPart(name, text) for name, text, encoding in files if encoding == "utf8"),
    ]


def scan(parts: Iterable[ScannedPart]) -> ArtifactScanRead:
    """What the parts' text matches, in the order given, within the limits above."""
    findings: list[ArtifactFindingRead] = []
    budget = MAX_SCANNED_CHARS
    complete = True
    for part in parts:
        if budget <= 0 or len(findings) == MAX_FINDINGS:
            complete = complete and not part.text
            continue
        text = part.text[:budget]
        complete = complete and len(text) == len(part.text)
        budget -= len(text)
        scanner = (
            _EVERY_THREAT
            if PurePosixPath(part.location).suffix.lower() in _MARKDOWN_SUFFIXES
            else _NO_COMMENTS
        )
        for found in scanner.scan(text, source=part.location).findings:
            if len(findings) == MAX_FINDINGS:
                complete = False
                break
            findings.append(
                ArtifactFindingRead(
                    location=part.location,
                    threat=found.threat,
                    pattern=found.pattern,
                    excerpt=found.excerpt,
                )
            )
    return ArtifactScanRead(findings=findings, complete=complete)


async def scan_off_loop(parts: Iterable[ScannedPart]) -> ArtifactScanRead:
    """`scan` on the blocking pool, so a large source does not stall every other request.

    The parts are read here first: a scan runs on another thread, and a lazily
    loaded relationship must be reached on the loop that owns its session.
    """
    return await run_blocking(scan, list(parts))
