"""The skills listing, through the app.

`tests/api/test_platform_routes.py` proves the route is gated on
`skills:view` and nothing else; `tests/test_skills.py` proves the service
filters and pages where the database is. What is left is the response itself:
the listing is where a card learns how many files a skill has, which shelf it
sits on, and whether it shipped with the deployment - none of which is a column
the ORM row hands over as-is.

Which is why these run the real service and stub the repository instead: the
assembly lives in `SkillService.list_readable`, and a stubbed service would
prove only that the route returns whatever it was handed.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.skill_usage import SkillUsageRead
from app.services import skill_library
from app.services.authz.types import Credential, Execution, Principal
from app.services.resource_usage import SkillBindings
from app.services.skills import SkillService

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _used_nowhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """No agent binds anything here; `test_resource_usage` covers the query."""

    async def nowhere(*_args: object, resource_ids: list[UUID], **_kwargs: object):
        return {resource_id: [] for resource_id in resource_ids}

    async def no_skill_agents(*_args: object, skill_ids: list[UUID], **_kwargs: object):
        return {skill_id: [] for skill_id in skill_ids}

    async def no_forks(*_args: object, skill_ids: list[UUID], **_kwargs: object):
        return dict.fromkeys(skill_ids, 0)

    async def no_bindings(*_args: object, **_kwargs: object) -> SkillBindings:
        return SkillBindings(serving={}, drafting={}, agents={})

    monkeypatch.setattr("app.services.skills.agents_serving_skills", no_skill_agents)
    monkeypatch.setattr("app.services.skills.skill_bindings", no_bindings)
    monkeypatch.setattr("app.services.skills.agents_drafting_skills", no_skill_agents)
    monkeypatch.setattr("app.services.skills.groups_sharing", nowhere)
    monkeypatch.setattr("app.services.skills.skill_version_repo.count_active_forks", no_forks)


_ORGANIZATION_ID = uuid.uuid4()

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]


def _row(
    name: str, *, category: str | None = None, files: int = 0, visibility: str = "org"
) -> MagicMock:
    row = MagicMock()
    row.id = uuid.uuid4()
    row.name = name
    row.description = f"What {name} is for."
    row.category = category
    row.visibility = visibility
    # Text, not a mock attribute: the listing reads the opening of the body.
    row.content = f"# {name}\n\nWhen to use it."
    row.resources = [MagicMock() for _ in range(files)]
    return row


@pytest.fixture
def repo() -> MagicMock:
    """The two queries the listing makes, stubbed at the database edge."""
    stub = MagicMock()
    stub.page_listing = AsyncMock(
        return_value=(
            [
                # A real library name next to one no deployment ships: the
                # `built_in` flag is a name match, and both halves of it matter.
                _row("refund-policy", category="support", files=2),
                _row("quarterly-report", files=0, visibility="private"),
            ],
            2,
        )
    )
    stub.list_categories_for_listing = AsyncMock(return_value=["operations", "support"])
    stub.listing_select = MagicMock(return_value=MagicMock())
    stub.listing_keys_select = MagicMock(return_value=MagicMock())
    return stub


@pytest.fixture
def client(repo: MagicMock, mock_redis: MagicMock) -> Iterator[OpenClient]:
    # An Owner reaches every skill in the organization, so the listing resolves
    # no grants and the repository is the only thing left to stand in for.
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    db = MagicMock()
    executed = MagicMock()
    executed.tuples.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=executed)
    repo.db = db
    app.dependency_overrides[deps.get_skill_service] = lambda: SkillService(db)

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    with (
        patch(
            "app.services.skills.AuthorizationService.filter_query",
            new=AsyncMock(side_effect=lambda _principal, _action, query: query),
        ),
        patch("app.services.skills.skill_repo.listing_select", repo.listing_select),
        patch("app.services.skills.skill_repo.listing_keys_select", repo.listing_keys_select),
        patch("app.services.skills.skill_repo.page_listing", repo.page_listing),
        patch(
            "app.services.skills.skill_repo.list_categories_for_listing",
            repo.list_categories_for_listing,
        ),
        # The whole catalog already present, so the listing's top-up stays
        # quiet - it has its own tests, and here it would reach for the
        # database this suite deliberately does not have.
        patch(
            "app.services.skills.skill_repo.list_names",
            AsyncMock(return_value={entry.name for entry in skill_library.library()}),
        ),
    ):
        yield open_client
    app.dependency_overrides.clear()


def _url(query: str = "") -> str:
    return f"{settings.API_V1_STR}/skills{query}"


async def _listed(open_client: OpenClient, query: str = "") -> dict[str, Any]:
    async with open_client() as http:
        response = await http.get(_url(query))
    assert response.status_code == 200
    return response.json()


class TestListing:
    async def test_each_skill_reports_how_many_files_it_carries(self, client: OpenClient):
        """The count is derived from the resources, not stored - so only the
        response can prove a card has a number to show."""
        body = await _listed(client)

        by_name = {item["name"]: item for item in body["items"]}
        assert by_name["refund-policy"]["file_count"] == 2
        assert by_name["quarterly-report"]["file_count"] == 0

    async def test_each_skill_says_who_it_reaches(self, client: OpenClient):
        """The card's audience line reads this; without it every skill on the
        page said "Private", including the ones everyone could open."""
        body = await _listed(client)

        by_name = {item["name"]: item for item in body["items"]}
        assert by_name["refund-policy"]["visibility"] == "org"
        assert by_name["quarterly-report"]["visibility"] == "private"

    async def test_a_skill_sharing_a_library_name_is_marked_built_in(self, client: OpenClient):
        """Installing copies, so the name is the only trace of where a skill
        came from - and a name the library never shipped must stay unmarked."""
        body = await _listed(client)

        by_name = {item["name"]: item for item in body["items"]}
        assert by_name["refund-policy"]["built_in"] is True
        assert by_name["quarterly-report"]["built_in"] is False

    async def test_each_skill_names_its_category_and_none_is_allowed(self, client: OpenClient):
        body = await _listed(client)

        by_name = {item["name"]: item for item in body["items"]}
        assert by_name["refund-policy"]["category"] == "support"
        assert by_name["quarterly-report"]["category"] is None

    async def test_the_filter_choices_ride_along_with_every_page(
        self, client: OpenClient, repo: MagicMock
    ):
        """The chips come from the whole organization, not from the page - a
        category whose skills fell on page two is still a chip on page one."""
        body = await _listed(client)

        assert body["categories"] == ["operations", "support"]
        assert repo.list_categories_for_listing.await_count == 1

    async def test_the_category_filter_and_sort_reach_the_query(
        self, client: OpenClient, repo: MagicMock
    ):
        """`category` repeats: two occurrences mean "either shelf", and both
        must reach the query - an encoding that kept the last one would
        silently narrow the filter."""
        await _listed(client, "?category=support&category=devops&sort=updated")

        kwargs = repo.listing_select.call_args_list[0].kwargs
        assert kwargs["categories"] == ["support", "devops"]
        assert kwargs["sort"] == "updated"

    async def test_a_sort_the_repository_does_not_know_is_refused(self, client: OpenClient):
        """`sort` is a Literal, so a typo is a 422 at the edge rather than an
        ORDER BY built from request input."""
        async with client() as http:
            response = await http.get(_url("?sort=oldest"))

        assert response.status_code == 422


class TestSections:
    """`GET /skills/sections`, with the rows stubbed where the database would answer.

    Which rows a caller may see, and the agents behind them, are proven against
    Postgres in `tests/integration/test_skill_sections.py`; here it is the
    route's contract - its parameters, its bounds and the shape it answers with.
    """

    @pytest.fixture
    def rows(self) -> dict[str, MagicMock]:
        return {
            name: _row(name, category=category, visibility=visibility)
            for name, category, visibility in (
                ("refund-policy", "Support", "org"),
                ("quarterly-report", "support", "private"),
                ("our-tone", None, "org"),
            )
        }

    @pytest.fixture
    def arranged(
        self, client: OpenClient, repo: MagicMock, rows: dict[str, MagicMock]
    ) -> Iterator[MagicMock]:
        from app.repositories.skill import SkillKey

        keys = [
            SkillKey(id=row.id, name=row.name, category=row.category, visibility=row.visibility)
            for row in rows.values()
        ]
        listed = MagicMock(return_value=MagicMock())
        by_id = {row.id: row for row in rows.values()}
        executed = MagicMock()
        executed.tuples.return_value.all.return_value = [
            (key.id, key.name, key.category, key.visibility) for key in keys
        ]
        repo.db.execute = AsyncMock(return_value=executed)
        with (
            patch("app.services.skills.skill_repo.listing_keys_select", listed),
            patch(
                "app.services.skills.skill_repo.get_many",
                AsyncMock(side_effect=lambda _db, ids, **_kw: {i: by_id[i] for i in ids}),
            ),
        ):
            yield listed

    async def test_each_arrangement_answers_with_counted_sections(
        self, client: OpenClient, arranged: MagicMock
    ):
        bodies = {}
        async with client() as http:
            for arrange in ("agent", "origin", "category"):
                response = await http.get(_url(f"/sections?arrange={arrange}&per_section=1"))
                assert response.status_code == 200
                bodies[arrange] = response.json()

        def laid_out(body: dict[str, Any]) -> list[tuple[str, int, int]]:
            return [
                (section["key"], section["count"], len(section["items"]))
                for section in body["sections"]
            ]

        assert laid_out(bodies["agent"]) == [("unused", 3, 1)]
        assert laid_out(bodies["origin"]) == [
            ("origin:org", 1, 1),
            ("origin:private", 1, 1),
            ("origin:platform", 1, 1),
        ]
        assert laid_out(bodies["category"]) == [("category:support", 2, 1), ("category:", 1, 1)]
        assert bodies["category"]["sections"][0]["category"] == "Support"
        assert all(body["total"] == 3 for body in bodies.values())

    async def test_the_filters_reach_the_query_that_counts(
        self, client: OpenClient, arranged: MagicMock
    ):
        async with client() as http:
            response = await http.get(
                _url("/sections?arrange=category&q=refund&category=Support&sort=updated")
            )

        assert response.status_code == 200
        kwargs = arranged.call_args.kwargs
        assert kwargs["search"] == "refund"
        assert kwargs["categories"] == ["Support"]
        assert kwargs["sort"] == "updated"

    async def test_an_arrangement_or_a_size_out_of_bounds_is_refused(self, client: OpenClient):
        async with client() as http:
            missing = await http.get(_url("/sections"))
            unknown = await http.get(_url("/sections?arrange=folder"))
            too_many = await http.get(_url("/sections?arrange=agent&per_section=51"))

        assert [missing.status_code, unknown.status_code, too_many.status_code] == [422] * 3

    async def test_a_section_of_the_flat_listing_is_one_arranged_section(
        self, client: OpenClient, arranged: MagicMock, repo: MagicMock, rows: dict[str, MagicMock]
    ):
        repo.page_listing.return_value = ([rows["quarterly-report"]], 1)
        async with client() as http:
            response = await http.get(_url("?section=origin:private"))

        assert response.status_code == 200
        paged = next(
            call
            for call in repo.listing_select.call_args_list
            if call.kwargs.get("only_ids") is not None
        )
        assert paged.kwargs["only_ids"] == [rows["quarterly-report"].id]
        assert [item["name"] for item in response.json()["items"]] == ["quarterly-report"]

    async def test_a_section_key_that_names_no_section_is_refused(self, client: OpenClient):
        async with client() as http:
            response = await http.get(_url("?section=folder:sales"))

        assert response.status_code == 400
        assert response.json()["error"]["details"]["fields"][0]["field"] == "section"


class TestUsage:
    async def test_the_window_reaches_the_service_and_is_bounded(self, client: OpenClient):
        skill_id = uuid.uuid4()
        read = SkillUsageRead(
            days=7,
            since=datetime.now(UTC),
            loads=0,
            agents=[],
            hidden_agents=1,
            hidden_loads=2,
        )
        with patch.object(SkillService, "usage", AsyncMock(return_value=read)) as usage:
            async with client() as http:
                answered = await http.get(_url(f"/{skill_id}/usage?days=7"))
                too_long = await http.get(_url(f"/{skill_id}/usage?days=91"))

        assert answered.status_code == 200
        assert answered.json()["hidden_agents"] == 1
        assert usage.await_args.args[1] == skill_id
        assert usage.await_args.kwargs == {"days": 7}
        assert too_long.status_code == 422
