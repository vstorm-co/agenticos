"""A member as the people around them see them, on a card by their face (#3902)."""

from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson


class PersonCardProject(BaseSchema):
    """A project both the reader and the person take part in."""

    id: UUID
    name: str


class PersonCardRead(ChatPerson):
    """Who a member is to the rest of their organization.

    `job_title` and `time_zone` are what the person wrote in their profile; the
    console shows the time zone as the person's local time, not by name.
    """

    role: str = Field(description="The person's role in the reader's organization.")
    custom_role_name: str | None = None
    job_title: str | None = None
    time_zone: str | None = Field(
        default=None, description="An IANA time zone, e.g. Europe/Warsaw."
    )
    shared_projects: list[PersonCardProject] = Field(
        description=(
            "The most recently changed projects the person owns or was given access to, "
            "among those the reader may open. A project open to the whole organization "
            "is not listed for that alone."
        )
    )
    shared_projects_total: int = Field(description="How many such projects there are in all.")
