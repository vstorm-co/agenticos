"""Buttons shared by channel answers and messages from workflows."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, field_validator


class MessageButton(BaseModel):
    """A link opens in the browser. A reply sends exactly the visible label."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    label: str = Field(min_length=1, max_length=75, description="Short text shown on the button")
    url: str | None = Field(
        default=None, max_length=2000, description="HTTPS link, or omit to reply with the label"
    )

    @field_validator("label")
    @classmethod
    def printable(cls, label: str) -> str:
        if not label.isprintable():
            raise ValueError("Use a single line of visible text")
        return label

    @field_validator("url")
    @classmethod
    def https(cls, url: str | None) -> str | None:
        if url is not None:
            parsed = HttpUrl(url)
            if (
                not url.startswith("https://")
                or parsed.username
                or parsed.password
                or "\\" in url
                or any(c.isspace() for c in url)
            ):
                raise ValueError("Use an HTTPS address without credentials or spaces")
        return url


def _distinct(buttons: list[MessageButton]) -> list[MessageButton]:
    if len({button.label.casefold() for button in buttons}) != len(buttons):
        raise ValueError("Give each button a different label")
    return buttons


type MessageButtons = Annotated[list[MessageButton], Field(max_length=3), AfterValidator(_distinct)]
