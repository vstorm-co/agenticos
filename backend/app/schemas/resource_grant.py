"""Schemas for per-resource sharing."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.db.models.resource_grant import GrantLevelLiteral, Visibility
from app.schemas.base import BaseSchema

VisibilityLiteral = Literal["private", "team", "org"]
DiscussionAccess = Literal["view", "comment"]


def as_visibility(value: str) -> VisibilityLiteral:
    """One column's string as the vocabulary the API publishes.

    A visibility is a `String` column under a check constraint, so what comes
    back from the database is `str` as far as anything reading it can tell. This
    is where that becomes the three values the schema promises - and where a row
    holding anything else fails loudly, rather than being serialized into a
    response whose own OpenAPI schema forbids it.
    """
    match value:
        case "private" | "team" | "org":
            return value
        case _:
            raise ValueError(f"Not a visibility: {value!r}")


class ResourceGrantRead(BaseSchema):
    """One member's or one group's access to one resource.

    Exactly one of `subject_user_id` and `subject_group_id` is set - the
    database's `ck_resource_grant_one_subject` holds it, so a client can branch
    on which is present.
    """

    id: UUID
    subject_user_id: UUID | None = None
    subject_email: str | None = None
    subject_group_id: UUID | None = None
    subject_group_name: str | None = None
    resource_type: str
    resource_id: UUID
    level: GrantLevelLiteral
    discussion: DiscussionAccess | None = None

    @classmethod
    def of(
        cls,
        grant: Any,
        *,
        emails: Mapping[UUID, str | None],
        group_names: Mapping[UUID, str],
    ) -> ResourceGrantRead:
        """One grant row as the API shows it, with its subject's name resolved."""
        user_id: UUID | None = grant.subject_user_id
        group_id: UUID | None = grant.subject_group_id
        return cls(
            id=grant.id,
            subject_user_id=user_id,
            subject_email=emails.get(user_id) if user_id is not None else None,
            subject_group_id=group_id,
            subject_group_name=group_names.get(group_id) if group_id is not None else None,
            resource_type=grant.resource_type,
            resource_id=grant.resource_id,
            level=grant.level,
            discussion=getattr(grant, "discussion", None),
        )


class ResourceGrantUpsert(BaseSchema):
    """Share a resource with a member or a group, or change the level of an existing share."""

    subject_user_id: UUID | None = None
    subject_group_id: UUID | None = None
    level: GrantLevelLiteral = Field(
        default="read",
        description=(
            "For agents: use_only chats without configuration, read sees configuration, "
            "use chats and sees configuration, edit also changes it; "
            "for other resources read sees configuration, use also runs it, edit also changes it; "
            "edit_data, for pages only, is an edit whose republishes the owner has "
            "consented to in advance"
        ),
    )
    discussion: DiscussionAccess | None = Field(
        default=None, description="Apps read grant only. Omit to keep discussions private."
    )
    confirmed: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Granting or raising to edit_data: the id of the text the person confirmed, "
            "as the console names it. Recorded in the audit entry"
        ),
    )

    @model_validator(mode="after")
    def one_subject(self) -> ResourceGrantUpsert:
        """A share has one subject: a person or a group, named by exactly one field."""
        if self.discussion is not None and self.level != "read":
            raise ValueError("Discussion access applies only to a read grant")
        if (self.subject_user_id is None) == (self.subject_group_id is None):
            raise ValueError("Name exactly one of subject_user_id and subject_group_id")
        return self


class SharingDeferred(BaseSchema):
    """The answer to a share that a resource type's guard turned into a request, and did
    not apply."""

    status: Literal["requested"] = "requested"
    request_id: UUID
    waiting_for: str | None = Field(
        default=None, description="Who decides it, by name; null when it has nobody left to"
    )


class ResourceSharing(BaseSchema):
    """The whole sharing state of one resource: who owns it, how visible it is, who it is shared with."""

    resource_type: str
    resource_id: UUID
    owner_user_id: UUID | None
    visibility: VisibilityLiteral
    grants: list[ResourceGrantRead]
    may_change_owner: bool = Field(
        default=False,
        description=(
            "Whether the caller may hand it to another member: its owner, or an Owner or "
            "Admin, signed in as themselves. Always false for a kind that cannot change hands"
        ),
    )

    @classmethod
    def of(
        cls,
        resource: Any,
        *,
        resource_type: str,
        grants: Sequence[Any],
        emails: Mapping[UUID, str | None],
        group_names: Mapping[UUID, str],
        may_change_owner: bool = False,
    ) -> ResourceSharing:
        """Assemble the response from a row, its grants and the looked-up names.

        On the schema rather than in the route module: turning rows into the
        response shape is what a schema is for, and the route that had it was
        the only thing standing between three resource types and a fourth
        copying it.

        `emails` and `group_names` are separate lookups because a grant stores
        an id and the UI shows a name; a grant for somebody no longer in the
        organization resolves to `None` rather than dropping the row, so an
        admin can still see - and revoke - access nobody can explain.
        """
        return cls(
            resource_type=resource_type,
            resource_id=resource.id,
            owner_user_id=resource.owner_user_id,
            visibility=resource.visibility,
            grants=[
                ResourceGrantRead.of(grant, emails=emails, group_names=group_names)
                for grant in grants
            ],
            may_change_owner=may_change_owner,
        )


class NewOwner(BaseSchema):
    """Hand something to another active member of its organization."""

    user_id: UUID = Field(description="The member who becomes its owner")


class OwnerTransfer(NewOwner):
    """Hand a shareable row to another member, and say whether its previous owner keeps editing."""

    keep_previous_owner: bool = Field(
        default=True,
        description=(
            "Leave the previous owner an edit grant, while they are still a member. False "
            "leaves them whatever else their role and grants give them"
        ),
    )


class OwnerTransferRead(BaseSchema):
    """What a transfer did. The caller may no longer see the row, so it carries no grants."""

    resource_type: str
    resource_id: UUID
    owner_user_id: UUID
    previous_owner_user_id: UUID | None
    kept_previous_owner: bool = Field(
        description="Whether the previous owner was left an edit grant"
    )


class VisibilityUpdate(BaseSchema):
    """Change how widely a resource is exposed within its organization."""

    visibility: VisibilityLiteral


class AudienceChoice(BaseSchema):
    """Who a new resource reaches, chosen in the control that creates it (#2072).

    The whole organization by default, because a company's agents and knowledge are
    for the company. Naming groups or people narrows it to them: the resource is
    created private and shared with each, so a department's skills, knowledge and
    agents stay the department's.
    """

    visibility: Visibility = Field(
        default=Visibility.ORG,
        description=(
            "`org` - the default - is everyone in the organization; `private` is the "
            "creator and whoever they share it with. Naming `group_ids` or `user_ids` "
            "makes it private."
        ),
    )
    group_ids: list[UUID] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "Limit it to these groups: it is created private and shared with each at "
            "`use`, so their members find it, run it and attach it to their agents."
        ),
    )

    user_ids: list[UUID] = Field(
        default_factory=list,
        max_length=50,
        description=("Limit it to these members as well, or instead: each gets it at `use`."),
    )

    @model_validator(mode="after")
    def _an_audience_narrows_it(self) -> Self:
        if self.group_ids or self.user_ids:
            self.visibility = Visibility.PRIVATE
        return self
