"""A request to share an App carries exactly the discussion rights the owner reviews."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError
from app.core.permissions import OrgRoleName
from app.db.models.artifact import Artifact
from app.db.models.artifact_share_request import ArtifactShareRequest, ShareRequestKind
from app.db.models.group import Group
from app.db.models.resource_grant import GrantLevel, ResourceGrant, Visibility
from app.repositories import artifact_repo, group_repo, member_repo, resource_grant_repo
from app.schemas.resource_grant import ResourceGrantUpsert
from app.services.access import ARTIFACT, COLLECTION
from app.services.artifact_request_service import ArtifactRequestService
from app.services.artifact_requests import _merged
from app.services.authz.types import Credential, Execution, Principal
from app.services.sharing import Deferred, ShareChange, SharingService

pytestmark = pytest.mark.anyio


def _owned_page() -> tuple[Principal, Artifact]:
    owner = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    page = Artifact(
        id=uuid4(),
        organization_id=owner.organization_id,
        owner_user_id=owner.user_id,
        visibility=Visibility.PRIVATE.value,
    )
    return owner, page


def test_repeated_requests_preserve_the_widest_grant_per_subject() -> None:
    person, team = uuid4(), uuid4()
    subjects = {"people": [{"user_id": str(person), "level": "read"}]}
    for change in (
        ShareChange(subject_user_id=person, level=GrantLevel.READ, discussion="comment"),
        ShareChange(subject_group_id=team, level=GrantLevel.READ, discussion="view"),
        ShareChange(subject_user_id=person, level=GrantLevel.READ, discussion="view"),
        ShareChange(subject_group_id=team, level=GrantLevel.READ),
        ShareChange(subject_group_id=team, level=GrantLevel.USE),
        ShareChange(visibility=Visibility.TEAM),
    ):
        visibility, subjects = _merged(None, subjects, change)
    assert visibility == "team"
    assert subjects == {
        "people": [{"user_id": str(person), "level": "read", "discussion": "comment"}],
        "groups": [{"group_id": str(team), "level": "read", "discussion": "view"}],
    }
    _, subjects = _merged(
        visibility, subjects, ShareChange(subject_group_id=team, level=GrantLevel.EDIT)
    )
    assert subjects["groups"] == [{"group_id": str(team), "level": "edit"}]


@pytest.mark.security
@pytest.mark.parametrize("held", [GrantLevel.READ, GrantLevel.USE])
async def test_an_editors_extension_of_an_existing_reader_is_deferred_to_the_owner(
    held: GrantLevel,
) -> None:
    db = MagicMock(spec=AsyncSession)
    owner, page = _owned_page()
    editor = Principal(
        user_id=uuid4(),
        organization_id=owner.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    person, team = uuid4(), uuid4()
    grants = [
        ResourceGrant(subject_user_id=person, level=held.value),
        ResourceGrant(subject_group_id=team, level="read", discussion="view"),
    ]
    requested = ArtifactShareRequest(id=uuid4())
    sharing = SharingService(db)
    with (
        patch.object(resource_grant_repo, "get_level", return_value=GrantLevel.EDIT),
        patch.object(resource_grant_repo, "list_for_resource", return_value=grants),
        patch.object(resource_grant_repo, "upsert") as share,
        patch.object(resource_grant_repo, "upsert_for_group") as share_group,
        patch.object(member_repo, "get"),
        patch.object(group_repo, "get", return_value=Group(id=team, name="Sales")),
        patch.object(artifact_repo, "lock"),
        patch.object(
            artifact_repo, "latest_version", return_value=MagicMock(bindings=[{"name": "Sales"}])
        ),
        patch(
            "app.services.artifact_request_service.file_audience_request", return_value=requested
        ) as file,
        patch.object(ArtifactRequestService, "_waiting_for", return_value="Olga"),
    ):
        result = await sharing.share(
            editor,
            page,
            resource_type=ARTIFACT,
            subject_user_id=person,
            level=GrantLevel.READ,
            discussion="view",
        )
        group_result = await sharing.share_with_group(
            editor,
            page,
            resource_type=ARTIFACT,
            group_id=team,
            level=GrantLevel.READ,
            discussion="comment",
        )
    assert result == group_result == Deferred(request_id=requested.id, waiting_for="Olga")
    assert [call.args[3] for call in file.await_args_list] == [
        [ShareChange(subject_user_id=person, level=GrantLevel.READ, discussion="view")],
        [ShareChange(subject_group_id=team, level=GrantLevel.READ, discussion="comment")],
    ]
    share.assert_not_awaited()
    share_group.assert_not_awaited()


async def test_review_and_grants_match_for_groups_readers_and_older_requests() -> None:
    db = MagicMock(spec=AsyncSession)
    owner, page = _owned_page()
    person, old_reader, team = uuid4(), uuid4(), uuid4()
    request = ArtifactShareRequest(
        kind=ShareRequestKind.AUDIENCE.value,
        requested_subjects={
            "people": [
                {"user_id": str(person), "level": "read", "discussion": "comment"},
                {"user_id": str(old_reader), "level": "read"},
            ],
            "groups": [{"group_id": str(team), "level": "read", "discussion": "view"}],
        },
    )
    service = ArtifactRequestService(db)
    shown = service._subjects(request, {person: "ann@example.org"}, {team: "Sales"})
    assert [(s.user_id, s.group_id, s.discussion) for s in shown] == [
        (person, None, "comment"),
        (old_reader, None, None),
        (None, team, "view"),
    ]
    grants = [ResourceGrant(subject_user_id=person, level="read", discussion="view")]
    with (
        patch.object(resource_grant_repo, "list_for_resource", return_value=grants),
        patch.object(resource_grant_repo, "upsert") as share,
        patch.object(resource_grant_repo, "upsert_for_group") as share_group,
        patch.object(artifact_repo, "lock"),
        patch.object(artifact_repo, "latest_version", return_value=None),
        patch.object(member_repo, "get"),
        patch.object(group_repo, "get", return_value=Group(id=team, name="Sales")),
        patch.object(SharingService, "_tell_the_group"),
        patch("app.services.sharing.record_audit") as audit,
    ):
        await service._apply(owner, page, request)
    assert [
        (c.kwargs["subject_user_id"], c.kwargs["discussion"]) for c in share.await_args_list
    ] == [
        (person, "comment"),
        (old_reader, None),
    ]
    [group_call] = share_group.await_args_list
    assert group_call.kwargs["subject_group_id"] == team
    assert group_call.kwargs["discussion"] == "view"
    assert [c.kwargs["details"].get("discussion") for c in audit.await_args_list] == [
        "comment",
        None,
        "view",
    ]


@pytest.mark.security
async def test_old_request_cannot_narrow_discussion_access() -> None:
    owner, page = _owned_page()
    person = uuid4()
    request = ArtifactShareRequest(
        kind=ShareRequestKind.AUDIENCE.value,
        requested_subjects={
            "people": [{"user_id": str(person), "level": "read", "discussion": "view"}]
        },
    )
    grants = [ResourceGrant(subject_user_id=person, level="read", discussion="comment")]
    with (
        patch.object(resource_grant_repo, "list_for_resource", return_value=grants),
        patch.object(SharingService, "share") as share,
    ):
        await ArtifactRequestService(MagicMock(spec=AsyncSession))._apply(owner, page, request)
    share.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize(("level", "discussion"), [("edit", "comment"), ("read", "invalid")])
async def test_invalid_discussion_grants_are_refused_before_any_change(
    level: str, discussion: str
) -> None:
    owner, page = _owned_page()
    group_id = uuid4()
    fields = {"level": level, "discussion": discussion}
    with pytest.raises(ValidationError):
        ResourceGrantUpsert.model_validate({"subject_group_id": group_id, **fields})

    request = ArtifactShareRequest(
        id=uuid4(),
        kind=ShareRequestKind.AUDIENCE.value,
        requested_visibility="org",
        requested_subjects={"groups": [{"group_id": str(group_id), **fields}]},
    )
    with (
        patch.object(SharingService, "set_visibility") as expose,
        pytest.raises(ConflictError) as refused,
    ):
        await ArtifactRequestService(MagicMock(spec=AsyncSession))._apply(owner, page, request)
    assert refused.value.details == {"request_id": request.id}
    expose.assert_not_awaited()


@pytest.mark.security
async def test_only_app_readers_can_receive_discussion_access() -> None:
    owner, page = _owned_page()
    sharing = SharingService(MagicMock(spec=AsyncSession))
    with patch.object(SharingService, "_require_edit", AsyncMock()):
        with pytest.raises(BadRequestError, match="discussion"):
            await sharing.share(
                owner,
                page,
                resource_type=COLLECTION,
                subject_user_id=uuid4(),
                level=GrantLevel.READ,
                discussion="view",
            )
        with pytest.raises(BadRequestError, match="discussion"):
            await sharing.share_with_group(
                owner,
                page,
                resource_type=ARTIFACT,
                group_id=uuid4(),
                level=GrantLevel.EDIT,
                discussion="comment",
            )
