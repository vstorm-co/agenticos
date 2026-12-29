"""A member as the people around them see them, on a card by their face (#3902).

Who they are in the organization, what they told agents about their work, and
the projects the reader and they both take part in. The projects are narrowed to
the ones the reader could open anyway, so a card never tells anyone that a
private project exists.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import CUSTOM_ROLE
from app.repositories import member_repo, project_repo, resource_grant_repo
from app.schemas.conversation import ChatPerson
from app.schemas.person import PersonCardProject, PersonCardRead
from app.services.access import PROJECT
from app.services.authz import Action, AuthorizationService
from app.services.custom_role import label_of

SHARED_PROJECTS_SHOWN = 5


class PersonCardService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def read(self, ctx: Principal, user_id: UUID) -> PersonCardRead:
        """The card of an active member of the caller's organization.

        Raises:
            NotFoundError: For anybody else - a person from another organization,
                a deactivated account or an id nobody has - alike, so the answer
                says nothing about which it was.
        """
        found = await member_repo.get_active_with_user(
            self.db, organization_id=ctx.organization_id, user_id=user_id
        )
        if found is None:
            raise NotFoundError(message="Person not found", details={"user_id": user_id})
        member, user = found
        visible = await AuthorizationService(self.db).filter_query(
            ctx,
            Action.PROJECTS_VIEW,
            project_repo.listing_select(organization_id=ctx.organization_id),
        )
        projects, total = await project_repo.list_shared_with(
            self.db,
            visible,
            person_id=user_id,
            person_shared_ids=await resource_grant_repo.list_shared_ids(
                self.db,
                organization_id=ctx.organization_id,
                subject_user_id=user_id,
                resource_type=PROJECT.key,
            ),
            limit=SHARED_PROJECTS_SHOWN,
        )
        return PersonCardRead(
            **ChatPerson.of(user).model_dump(),
            role=member.role,
            custom_role_name=label_of(member) if member.role == CUSTOM_ROLE else None,
            job_title=user.job_title,
            time_zone=user.time_zone,
            shared_projects=[PersonCardProject(id=p.id, name=p.name) for p in projects],
            shared_projects_total=total,
        )
