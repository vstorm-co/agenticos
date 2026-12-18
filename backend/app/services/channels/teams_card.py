"""Fixed Adaptive Card layout for Teams workflow activities.

Inputs are flat so each value can bind to a different workflow output. Teams
owns fonts, colours and image retrieval. No renderer or preview fetches URLs.
"""

import re
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    JsonValue,
    StringConstraints,
    model_validator,
)
from pydantic.functional_validators import AfterValidator

from app.core.exceptions import AppException


class CardTooLarge(AppException):
    message = "Shorten the Teams card so it fits in one message"
    code = "CHANNEL_CARD_TOO_LARGE"


def _https(url: str | None) -> str | None:
    """Accept an HTTPS DNS name, without userinfo, local names or literal IPs."""
    if url is None:
        return None
    parts = urlsplit(url)
    parsed = HttpUrl(url)
    host = (parsed.host or "").rstrip(".")
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or not url.isprintable()
        or any(c.isspace() for c in url)
        or "\\" in url
        or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", host
        )
        or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa"))
    ):
        raise ValueError("Use an HTTPS URL with a public domain name and no credentials")
    return url


# Put constraints outside the union so the workflow graph sees str | None.
CardUrl = Annotated[str | None, StringConstraints(max_length=2000), AfterValidator(_https)]
Label = Annotated[
    str | None,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=48, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
ShortText = Annotated[
    str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class TeamsCardFields(BaseModel):
    """Optional presentation shared by Teams send and update. The title enables the card."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    card_title: ShortText = Field(None, title="Card title")
    card_completed: bool = Field(False, title="Show as completed", strict=True)
    card_status: Label = Field(None, title="Status")
    card_subtitle: ShortText = Field(None, title="Subtitle")
    card_logo_url: CardUrl = Field(None, title="Logo URL")
    card_label_1: Label = Field(None, title="Label 1")
    card_value_1: ShortText = Field(None, title="Value 1")
    card_label_2: Label = Field(None, title="Label 2")
    card_value_2: ShortText = Field(None, title="Value 2")
    card_label_3: Label = Field(None, title="Label 3")
    card_value_3: ShortText = Field(None, title="Value 3")
    card_link_label: Label = Field(None, title="Link label")
    card_link_url: CardUrl = Field(None, title="Link URL")
    card_details: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)
    ] = Field(None, title="Details", json_schema_extra={"x-multiline": True})
    card_details_label: Label = Field(None, title="Details button label")

    def pairs(self) -> tuple[tuple[str | None, str | None], ...]:
        return (
            (self.card_label_1, self.card_value_1),
            (self.card_label_2, self.card_value_2),
            (self.card_label_3, self.card_value_3),
        )

    @model_validator(mode="after")
    def consistent_card(self) -> Self:
        if not self.card_title and any(
            getattr(self, name) for name in TeamsCardFields.model_fields
        ):
            raise ValueError("Set a card title to use Teams card fields")
        for index, (label, value) in enumerate(self.pairs(), 1):
            if bool(label) != bool(value):
                raise ValueError(f"Provide both label and value for fact {index}")
        if bool(self.card_link_url) != bool(self.card_link_label):
            raise ValueError("Provide both a link label and an HTTPS URL")
        if self.card_details_label and not self.card_details:
            raise ValueError("Provide details for the disclosure button")
        titles = self.action_labels()
        if len({title.casefold() for title in titles}) != len(titles):
            raise ValueError("Give each Teams action a different label")
        return self

    def action_labels(self) -> list[str]:
        """A disclosure, a link and a signed reply must be distinguishable."""
        titles: list[str] = []
        if self.card_link_label:
            titles.append(self.card_link_label)
        if self.card_details:
            titles.append(self.card_details_label or "Details")
        return titles


type Element = dict[str, JsonValue]


def _line(
    text: str,
    *,
    size: str = "Default",
    bold: bool = False,
    subtle: bool = False,
    color: str = "Default",
) -> Element:
    # TextRun displays bound fields literally, even if a value contains Markdown.
    return {
        "type": "RichTextBlock",
        "spacing": "Small",
        "inlines": [
            {
                "type": "TextRun",
                "text": text,
                "size": size,
                "weight": "Bolder" if bold else "Default",
                "isSubtle": subtle,
                "color": color,
            }
        ],
    }


def card_body(card: TeamsCardFields, text: str) -> list[JsonValue]:
    """Use a small completed heading and let omitted fields collapse naturally."""
    heading: list[JsonValue] = []
    if card.card_status:
        heading.append(
            _line(
                card.card_status,
                size="Small",
                bold=True,
                color="Good" if card.card_completed else "Accent",
            )
        )
    title = card.card_title or ""
    heading.append(
        _line(
            f"✅ {title}" if card.card_completed else title,
            size="Default" if card.card_completed else "Medium",
            bold=True,
        )
    )
    if card.card_subtitle:
        heading.append(_line(card.card_subtitle, subtle=True))
    body: list[JsonValue] = heading
    if card.card_logo_url:
        body = [
            {
                "type": "ColumnSet",
                "columns": [
                    {
                        "type": "Column",
                        "width": "auto",
                        "verticalContentAlignment": "Center",
                        "items": [
                            {
                                "type": "Image",
                                "url": card.card_logo_url,
                                "size": "Small",
                                "altText": title,
                            }
                        ],
                    },
                    {"type": "Column", "width": "stretch", "items": heading},
                ],
            }
        ]
    facts: list[JsonValue] = [
        {
            "type": "Column",
            "width": "stretch",
            "items": [_line(label, size="Small", subtle=True), _line(value, bold=True)],
        }
        for label, value in card.pairs()
        if label and value
    ]
    if facts:
        body.append({"type": "ColumnSet", "style": "emphasis", "columns": facts})
    body.append({"type": "TextBlock", "text": text, "wrap": True})
    if card.card_details:
        body.append(
            {
                "type": "TextBlock",
                "id": "details",
                "isVisible": False,
                "text": card.card_details,
                "wrap": True,
                "separator": True,
            }
        )
    return body


def card_actions(card: TeamsCardFields) -> list[Element]:
    """These actions are client-only. They never carry a workflow callback."""
    actions: list[Element] = []
    if card.card_link_url:
        actions.append(
            {"type": "Action.OpenUrl", "title": card.card_link_label, "url": card.card_link_url}
        )
    if card.card_details:
        actions.append(
            {
                "type": "Action.ToggleVisibility",
                "title": card.card_details_label or "Details",
                "targetElements": ["details"],
                "fallback": "drop",
            }
        )
    return actions
