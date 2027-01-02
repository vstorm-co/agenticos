"""The group and directory-mapping routes under `/orgs/{org_id}` (#1773).

The services decide who may do what and are tested over a real database in
`tests/integration/test_directory_groups.py`. Here the routes are driven through
the app with the service replaced: each hands the path's organization, the
caller and the body to the service, and serializes what comes back - including
the directory `source` a client branches on.
"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.user import User
from app.main import app
from app.schemas.group import (
    GroupDownRatedAnswer,
    GroupQualityDetail,
    GroupQualityList,
    GroupQualityRead,
    GroupSpendList,
    GroupSpendRead,
)
from app.services.exporting import ExportResult

pytestmark = pytest.mark.anyio

ORG = uuid4()
CALLER = SimpleNamespace(id=uuid4(), is_active=True, is_app_admin=False)
NOW = datetime(2026, 9, 25, tzinfo=UTC)
V1 = settings.API_V1_STR


def _group(name: str = "Finance") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        organization_id=ORG,
        name=name,
        description=None,
        icon=None,
        monthly_budget_usd=None,
        monetary_terms={},
        created_at=NOW,
    )


def _member_row(source: str = "directory") -> tuple[SimpleNamespace, str, str | None]:
    return (
        SimpleNamespace(user_id=uuid4(), source=source, is_lead=False, created_at=NOW),
        "jane@corp.example",
        "Jane",
    )


@pytest.fixture
def signed_in() -> None:
    """An Admin of the path's organization: the routes gate writes on
    `members:manage` in that organization before the service is reached (#2057)."""
    app.dependency_overrides[deps.get_current_user] = lambda: CALLER
    app.dependency_overrides[deps.get_path_org_context] = lambda: AuthContext(
        user_id=CALLER.id, organization_id=ORG, role=OrgRoleName.ADMIN
    )


@pytest.fixture
def groups(signed_in: None) -> MagicMock:
    service = MagicMock()
    app.dependency_overrides[deps.get_group_service] = lambda: service
    return service


@pytest.fixture
def mappings(signed_in: None) -> MagicMock:
    service = MagicMock()
    app.dependency_overrides[deps.get_directory_mapping_service] = lambda: service
    return service


class TestGroupRoutes:
    async def test_listing_reports_each_group_with_its_member_count(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        finance = _group()
        groups.list_groups = AsyncMock(return_value=[(finance, 3)])
        lead = User(id=uuid4(), email="ada@example.com", full_name="Ada", avatar_color=2)
        groups.first_members = AsyncMock(return_value={finance.id: [lead]})

        resp = await client.get(f"{V1}/orgs/{ORG}/groups")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "Finance"
        assert body["items"][0]["member_count"] == 3
        assert body["items"][0]["first_members"] == [
            {"user_id": str(lead.id), "name": "Ada", "has_avatar": False, "avatar_color": 2}
        ]
        assert groups.first_members.await_args.args[1] == [finance.id]
        (ctx,) = groups.list_groups.await_args.args
        assert (ctx.organization_id, ctx.user_id) == (ORG, CALLER.id)

    async def test_a_group_s_resources_are_listed_with_their_kind_and_level(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        from app.schemas.group import GroupResource

        shared = GroupResource(kind="skill", id=uuid4(), name="month-end-close", level="use")
        groups.resources = AsyncMock(return_value=[shared])

        resp = await client.get(f"{V1}/orgs/{ORG}/groups/{uuid4()}/resources")

        assert resp.status_code == 200
        assert resp.json()["items"][0] | {"id": None} == {
            "kind": "skill",
            "id": None,
            "name": "month-end-close",
            "level": "use",
        }

    def test_a_stored_icon_reads_back_as_one_of_the_marks_and_nothing_else(self) -> None:
        from app.schemas.group import as_group_icon

        assert as_group_icon("banknote") == "banknote"
        assert as_group_icon(None) is None
        with pytest.raises(ValueError, match="Not a group icon"):
            as_group_icon("rocket")

    async def test_creating_answers_201_with_an_empty_group(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        groups.create = AsyncMock(return_value=_group("Ops"))

        resp = await client.post(f"{V1}/orgs/{ORG}/groups", json={"name": "Ops"})

        assert resp.status_code == 201
        assert resp.json()["member_count"] == 0
        ctx, data = groups.create.await_args.args
        assert data.name == "Ops"
        assert (ctx.organization_id, ctx.user_id) == (ORG, CALLER.id)

    async def test_an_empty_name_never_reaches_the_service(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        groups.create = AsyncMock()

        resp = await client.post(f"{V1}/orgs/{ORG}/groups", json={"name": "   "})

        assert resp.status_code == 422
        groups.create.assert_not_awaited()

    async def test_updating_returns_the_group_with_its_count(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        group = _group("Renamed")
        groups.update = AsyncMock(return_value=(group, 5))

        resp = await client.patch(f"{V1}/orgs/{ORG}/groups/{group.id}", json={"name": "Renamed"})

        assert resp.status_code == 200
        assert (resp.json()["name"], resp.json()["member_count"]) == ("Renamed", 5)

    async def test_deleting_answers_204(self, client: AsyncClient, groups: MagicMock) -> None:
        groups.delete = AsyncMock()
        group_id = uuid4()

        resp = await client.delete(f"{V1}/orgs/{ORG}/groups/{group_id}")

        assert resp.status_code == 204
        ctx, deleted = groups.delete.await_args.args
        assert deleted == group_id
        assert (ctx.organization_id, ctx.user_id) == (ORG, CALLER.id)

    async def test_members_carry_who_put_them_there(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        groups.list_members = AsyncMock(
            return_value=[_member_row("directory"), _member_row("manual")]
        )

        resp = await client.get(f"{V1}/orgs/{ORG}/groups/{uuid4()}/members")

        assert [item["source"] for item in resp.json()["items"]] == ["directory", "manual"]
        assert resp.json()["total"] == 2

    async def test_adding_and_removing_a_member(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        row = _member_row("manual")
        groups.add_member = AsyncMock(return_value=row)
        groups.remove_member = AsyncMock()
        group_id, user_id = uuid4(), uuid4()

        added = await client.post(
            f"{V1}/orgs/{ORG}/groups/{group_id}/members", json={"user_id": str(user_id)}
        )
        removed = await client.delete(f"{V1}/orgs/{ORG}/groups/{group_id}/members/{user_id}")

        assert added.status_code == 201
        assert added.json()["email"] == "jane@corp.example"
        # The whole context, so the service holds a key to its scopes.
        assert groups.add_member.await_args.args[:3] == (ORG, group_id, user_id)
        assert groups.add_member.await_args.args[3].user_id == CALLER.id
        assert removed.status_code == 204
        assert groups.remove_member.await_args.args[:3] == (ORG, group_id, user_id)
        assert groups.remove_member.await_args.args[3].user_id == CALLER.id

    async def test_naming_a_lead(self, client: AsyncClient, groups: MagicMock) -> None:
        member, email, name = _member_row("manual")
        member.is_lead = True
        groups.set_lead = AsyncMock(return_value=(member, email, name))
        group_id, user_id = uuid4(), uuid4()

        resp = await client.patch(
            f"{V1}/orgs/{ORG}/groups/{group_id}/members/{user_id}", json={"is_lead": True}
        )

        assert resp.status_code == 200
        assert resp.json()["is_lead"] is True
        ctx, gid, uid = groups.set_lead.await_args.args
        assert (gid, uid) == (group_id, user_id)
        assert (ctx.organization_id, ctx.user_id) == (ORG, CALLER.id)
        assert groups.set_lead.await_args.kwargs == {"is_lead": True}

    async def test_offering_and_sharing_from_a_group_s_page(
        self, client: AsyncClient, signed_in: None
    ) -> None:
        service = MagicMock()
        app.dependency_overrides[deps.get_group_sharing_service] = lambda: service
        item_id = uuid4()
        service.shareable = AsyncMock(
            return_value=[
                SimpleNamespace(kind="skill", id=item_id, name="Month-end close", level="use")
            ]
        )
        service.share = AsyncMock()
        group_id = uuid4()

        offered = await client.get(f"{V1}/orgs/{ORG}/groups/{group_id}/shareable")
        shared = await client.post(
            f"{V1}/orgs/{ORG}/groups/{group_id}/shares",
            json={"items": [{"kind": "skill", "id": str(item_id)}], "level": "read"},
        )

        assert offered.json()["items"][0]["name"] == "Month-end close"
        assert shared.status_code == 204
        assert service.share.await_args.kwargs == {"level": "read"}
        assert service.share.await_args.args[2][0].id == item_id

    async def test_each_department_s_month_and_one_department_s_export(
        self, client: AsyncClient, signed_in: None
    ) -> None:
        service = MagicMock()
        app.dependency_overrides[deps.get_group_spend_service] = lambda: service
        group_id = uuid4()
        service.month = AsyncMock(
            return_value=GroupSpendList(
                since=NOW,
                items=[
                    GroupSpendRead(
                        group_id=group_id,
                        name="Finance",
                        member_count=3,
                        monthly_budget_usd=Decimal("50"),
                        spent_usd=Decimal("41.5"),
                        run_count=12,
                    )
                ],
            )
        )
        service.export = AsyncMock(
            return_value=ExportResult(
                content="member,agent,runs,cost_usd\n", filename="Finance-spend.csv", row_count=0
            )
        )

        month = await client.get(f"{V1}/orgs/{ORG}/groups/spend")
        export = await client.get(f"{V1}/orgs/{ORG}/groups/{group_id}/spend.csv")

        assert month.json()["items"][0]["spent_usd"] == "41.5"
        assert export.headers["content-type"].startswith("text/csv")
        assert "Finance-spend.csv" in export.headers["content-disposition"]
        assert service.export.await_args.args[1] == group_id

    async def test_each_department_s_ratings_and_one_department_s_detail(
        self, client: AsyncClient, signed_in: None
    ) -> None:
        """The window is the dashboard's, spelled `from`/`to` like `/stats` (#2101)."""
        service = MagicMock()
        app.dependency_overrides[deps.get_group_quality_service] = lambda: service
        group_id, run_id = uuid4(), uuid4()
        service.overview = AsyncMock(
            return_value=GroupQualityList(
                from_date=NOW.date(),
                to_date=NOW.date(),
                items=[GroupQualityRead(group_id=group_id, name="Finance", likes=3, dislikes=1)],
            )
        )
        service.detail = AsyncMock(
            return_value=GroupQualityDetail(
                group_id=group_id,
                from_date=NOW.date(),
                to_date=NOW.date(),
                likes=3,
                dislikes=1,
                top_agents=[],
                down_rated=[GroupDownRatedAnswer(rated_at=NOW, comment="Wrong", run_id=run_id)],
            )
        )

        overview = await client.get(
            f"{V1}/orgs/{ORG}/groups/quality", params={"from": "2026-10-01", "to": "2026-10-11"}
        )
        detail = await client.get(f"{V1}/orgs/{ORG}/groups/{group_id}/quality")

        assert overview.json()["items"][0]["dislikes"] == 1
        assert str(service.overview.await_args.kwargs["from_date"]) == "2026-10-01"
        assert detail.json()["down_rated"][0]["run_id"] == str(run_id)
        assert service.detail.await_args.args[1] == group_id
        assert service.detail.await_args.kwargs == {"from_date": None, "to_date": None}

    @pytest.mark.security
    async def test_a_refusal_from_the_service_is_a_403(
        self, client: AsyncClient, groups: MagicMock
    ) -> None:
        groups.create = AsyncMock(side_effect=AuthorizationError(message="no"))

        resp = await client.post(f"{V1}/orgs/{ORG}/groups", json={"name": "Ops"})

        assert resp.status_code == 403


class TestDirectoryMappingRoutes:
    async def test_listing_names_the_group_each_mapping_places_people_in(
        self, client: AsyncClient, mappings: MagicMock
    ) -> None:
        mapping = SimpleNamespace(
            id=uuid4(),
            organization_id=ORG,
            external_group="cn=finance,dc=corp",
            role="builder",
            group_id=uuid4(),
            created_at=NOW,
            custom_role_id=None,
            custom_role=None,
            priority=0,
        )
        mappings.list_mappings = AsyncMock(return_value=[(mapping, "Finance")])

        resp = await client.get(f"{V1}/orgs/{ORG}/directory-mappings")

        item = resp.json()["items"][0]
        assert (item["external_group"], item["role"], item["group_name"]) == (
            "cn=finance,dc=corp",
            "builder",
            "Finance",
        )

    async def test_creating_folds_the_group_name_and_answers_201(
        self, client: AsyncClient, mappings: MagicMock
    ) -> None:
        async def create(ctx, data):
            return (
                SimpleNamespace(
                    id=uuid4(),
                    organization_id=ctx.organization_id,
                    external_group=data.external_group,
                    role=data.role,
                    group_id=None,
                    created_at=NOW,
                    custom_role_id=None,
                    custom_role=None,
                    priority=0,
                ),
                None,
            )

        mappings.create = AsyncMock(side_effect=create)

        resp = await client.post(
            f"{V1}/orgs/{ORG}/directory-mappings",
            json={"external_group": "CN=Finance,DC=Corp", "role": "member"},
        )

        assert resp.status_code == 201
        assert resp.json()["external_group"] == "cn=finance,dc=corp"

    @pytest.mark.security
    async def test_owner_is_never_a_mapped_role(
        self, client: AsyncClient, mappings: MagicMock
    ) -> None:
        mappings.create = AsyncMock()

        resp = await client.post(
            f"{V1}/orgs/{ORG}/directory-mappings",
            json={"external_group": "cn=everyone", "role": "owner"},
        )

        assert resp.status_code == 422
        mappings.create.assert_not_awaited()

    async def test_deleting_answers_204(self, client: AsyncClient, mappings: MagicMock) -> None:
        mappings.delete = AsyncMock()
        mapping_id = uuid4()

        resp = await client.delete(f"{V1}/orgs/{ORG}/directory-mappings/{mapping_id}")

        assert resp.status_code == 204
        (ctx, deleted_id) = mappings.delete.await_args.args
        assert deleted_id == mapping_id
        assert ctx.user_id == CALLER.id
        assert ctx.organization_id == ORG
