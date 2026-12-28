"""Pattern-match warnings on text that agents load, as the person reviewing it reads them."""

from pydantic import Field
from pydantic_ai_harness.artifact_scanning import ArtifactThreat

from app.schemas.base import BaseSchema


class ArtifactFindingRead(BaseSchema):
    """One stretch of text that matched a pattern associated with an attack."""

    location: str = Field(
        description=(
            "Where in the source the text is: a field such as `description` or `content`, "
            "or a file path within a skill, such as `SKILL.md` or `references/api.md`"
        )
    )
    threat: ArtifactThreat = Field(
        description=(
            "What the pattern points at: `injection`, `role_override`, `exfiltration`, "
            "`html_comment` or `invisible_unicode`"
        )
    )
    pattern: str = Field(description="The name of the pattern that matched")
    excerpt: str = Field(
        description=(
            "The matched text, at most 80 characters, with invisible characters written "
            "as code points such as `U+200B`"
        )
    )


class ArtifactScanRead(BaseSchema):
    """What a scan of a source's text found.

    A pattern match, not a verdict: legitimate text can match, and text that
    matches nothing is not thereby safe. A finding blocks nothing and changes
    nothing about how agents read the source.
    """

    findings: list[ArtifactFindingRead] = Field(default_factory=list)
    complete: bool = Field(
        default=True,
        description=(
            "False when the source was longer than the scan reads, or the scan stopped at "
            "its findings cap before reading all of it"
        ),
    )
