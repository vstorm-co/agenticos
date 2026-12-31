"""What `GET /runs` accepts, and what it refuses.

The filters themselves are proven against a real database in
`tests/integration/test_run_history_filters.py` - which rows a `WHERE` returns is
not a question this layer can answer. What belongs here is the wiring: that each
query parameter reaches the service as the filter it names, that a comma-separated
`status` arrives as several, and that a value outside the enum is refused instead
of quietly matching nothing.

That last one matters more than it looks. `status` and `surface` are string
columns, so an unvalidated `?status=complete` would return an empty page - and an
empty page is what "nothing went wrong this week" looks like.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.failures import ASK_ALL_OWNER_LOST_CONFIGURATION
from app.api import deps
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import AgentRun, ProactiveWork, RunSource, RunSurface
from app.main import app
from app.repositories.agent_run import RunsLeftOut
from app.schemas.agent_run import RunOriginRead, RunSkillUseRead
from app.schemas.eval_run import EvalCaseLinkRead
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

_ORGANIZATION_ID = uuid4()
_CONVERSATION_ID = uuid4()


_SKILL_ID = uuid4()


@asynccontextmanager
async def _client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    context = Principal(
        user_id=uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=OrgRoleName.OWNER.value,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_agent_runner_service] = lambda: service
    skills = MagicMock()
    skills.used_in_run = AsyncMock(
        return_value=[
            RunSkillUseRead(skill_id=_SKILL_ID, name="returns", version=2, fork=None, loaded=True)
        ]
    )
    app.dependency_overrides[deps.get_skill_service] = lambda: skills
    outcomes = MagicMock(list_for_run=AsyncMock(return_value=[]))
    app.dependency_overrides[deps.get_run_outcome_service] = lambda: outcomes
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _service() -> MagicMock:
    service = MagicMock()
    service.list_runs = AsyncMock(return_value=([], 0))
    service.previews = AsyncMock(return_value={})
    service.voice_chains = AsyncMock(return_value={})
    service.origins = AsyncMock(return_value={})
    return service


async def _filters_for(query: str) -> Any:
    """The `RunFilters` the route built from this query string."""
    service = _service()
    async with _client(service) as client:
        response = await client.get(f"/api/v1/runs{query}")
    assert response.status_code == 200, response.text
    return service.list_runs.await_args.kwargs["filters"]


class TestTheFiltersReachTheService:
    async def test_a_comma_separated_status_arrives_as_all_of_them(self):
        """`?status=failed,budget_exceeded` is the show-me-the-problems query.
        Taking one value would silently answer half of it. The set travels inside
        `RunFilters`, so the page query and the count query cannot come to apply a
        different status clause."""
        filters = await _filters_for("?status=failed,budget_exceeded")

        assert filters.statuses == ["failed", "budget_exceeded"]

    async def test_an_unknown_status_is_refused_rather_than_matching_nothing(self):
        """A status the vocabulary does not hold is a 422 naming it, not a filter
        that silently returns an empty page - which reads as an organization with
        nothing wrong."""
        async with _client(_service()) as client:
            response = await client.get("/api/v1/runs?status=exploded")

        assert response.status_code == 422
        assert "exploded" in response.text

    async def test_a_request_with_no_filters_narrows_nothing(self):
        filters = await _filters_for("")

        assert filters.statuses is None
        assert filters.surface is None
        assert (filters.started_from, filters.started_to) == (None, None)

    async def test_a_list_without_platform_work_says_what_it_left_out(self):
        agent_id, parent_run_id = uuid4(), uuid4()
        service = _service()
        service.background_left_out = AsyncMock(
            return_value=RunsLeftOut(run_count=31, cost_usd=Decimal("0.42"), partial_run_count=2)
        )
        async with _client(service) as client:
            response = await client.get(
                f"/api/v1/runs?include_background=false&agent_id={agent_id}"
                f"&parent_run_id={parent_run_id}&include_delegations=true&status=failed"
            )

        assert response.json() == {
            "items": [],
            "total": 0,
            "background_left_out": {"run_count": 31, "cost_usd": "0.42", "partial_run_count": 2},
        }
        listed = service.list_runs.await_args.kwargs
        assert listed["filters"].include_background is False
        same_rows = {
            "agent_id": agent_id,
            "parent_run_id": parent_run_id,
            "include_delegations": True,
            "filters": listed["filters"],
        }
        assert service.background_left_out.await_args.kwargs == same_rows
        assert {name: listed[name] for name in same_rows} == same_rows

    async def test_a_list_that_leaves_nothing_out_does_not_count_it(self):
        service = _service()
        async with _client(service) as client:
            response = await client.get("/api/v1/runs?exclude_surface=eval")

        assert response.json() == {"items": [], "total": 0, "background_left_out": None}
        assert service.list_runs.await_args.kwargs["filters"].include_background is True
        service.background_left_out.assert_not_called()

    async def test_every_column_a_filter_names_is_passed_through(self):
        user_id, environment_id, exposure_id, version_id = (
            uuid4(),
            uuid4(),
            uuid4(),
            uuid4(),
        )
        filters = await _filters_for(
            f"?surface=slack&user_id={user_id}&environment_id={environment_id}"
            f"&exposure_id={exposure_id}&agent_version_id={version_id}"
            "&started_from=2026-08-01T00:00:00Z&started_to=2026-08-06T23:59:59Z"
        )

        assert filters.surface == "slack"
        assert filters.exclude_surface is None
        assert filters.user_id == user_id
        assert filters.environment_id == environment_id
        assert filters.exposure_id == exposure_id
        assert filters.agent_version_id == version_id
        assert filters.started_from.isoformat() == "2026-08-01T00:00:00+00:00"
        assert filters.started_to.isoformat() == "2026-08-06T23:59:59+00:00"

    async def test_the_eval_traffic_can_be_left_out(self):
        filters = await _filters_for("?exclude_surface=eval")

        assert filters.exclude_surface == "eval"

    async def test_one_kind_of_platform_work_can_be_asked_for(self):
        filters = await _filters_for("?source=platform_work&platform_work_kind=follow_ups")

        assert (filters.source, filters.platform_work_kind) == ("platform_work", "follow_ups")
        assert (await _filters_for("")).platform_work_kind is None

    async def test_a_kind_of_platform_work_nobody_has_is_refused(self):
        async with _client(_service()) as client:
            response = await client.get("/api/v1/runs?platform_work_kind=briefing")

        assert response.status_code == 422

    @pytest.mark.parametrize("name", [*RunSurface, *ProactiveWork])
    async def test_a_run_is_found_by_its_surface_and_by_what_it_is_called(self, name: str):
        """What a run answers as `surface_name` is asked for in the same words."""
        assert (await _filters_for(f"?surface={name}")).surface == name

    @pytest.mark.parametrize("source", list(RunSource))
    async def test_the_source_reaches_the_filters(self, source: RunSource):
        assert (await _filters_for(f"?source={source}")).source is source

    async def test_an_unknown_source_is_refused(self):
        async with _client(_service()) as client:
            assert (await client.get("/api/v1/runs?source=judges")).status_code == 422


class TestSortingIsChosenFromTwoOrdersAndNotFromAColumnName:
    """An `order_by` built from a query string is an injection surface, and these
    are the two orders the page has a reason to offer."""

    async def test_the_slowest_first(self):
        service = _service()
        async with _client(service) as client:
            response = await client.get("/api/v1/runs?order_by=duration&descending=true")

        assert response.status_code == 200
        assert service.list_runs.await_args.kwargs["order_by"].value == "duration"
        assert service.list_runs.await_args.kwargs["descending"] is True

    async def test_the_heaviest_first(self):
        service = _service()
        async with _client(service) as client:
            response = await client.get("/api/v1/runs?order_by=tokens")

        assert response.status_code == 200
        assert service.list_runs.await_args.kwargs["order_by"].value == "tokens"

    async def test_a_column_name_is_not_an_order(self):
        async with _client(_service()) as client:
            response = await client.get("/api/v1/runs?order_by=cost_usd")

        assert response.status_code == 422

    async def test_the_default_is_the_feed(self):
        service = _service()
        async with _client(service) as client:
            await client.get("/api/v1/runs")

        assert service.list_runs.await_args.kwargs["order_by"].value == "started_at"
        assert service.list_runs.await_args.kwargs["descending"] is True


class TestAskingWhatPeopleThoughtOfIt:
    async def test_the_runs_somebody_said_were_wrong(self):
        filters = await _filters_for("?rated=down")

        assert filters.rated.value == "down"

    async def test_a_third_verdict_is_refused(self):
        """There are two, and a run either has one or does not. `?rated=meh` must
        not answer with an empty page - the queue this filter exists for is the one
        an operator is reading to find real complaints."""
        async with _client(_service()) as client:
            response = await client.get("/api/v1/runs?rated=meh")

        assert response.status_code == 422


class TestWhatIsRefusedRatherThanMatchedAgainstNothing:
    @pytest.mark.parametrize(
        "query",
        [
            "?status=complete",
            "?surface=carrier-pigeon",
            "?started_from=last-tuesday",
            "?user_id=not-a-uuid",
            # `playground` is a `RunSurface` value nothing assigns, so a filter
            # offering it would answer with nothing on every deployment for ever
            # (#207). Refusing it is the shape of the fix: the vocabulary is
            # exactly the surfaces that exist. (`schedule` used to sit here too;
            # agenticos#44 gave it a writer - the trigger heartbeat - so it is a
            # valid filter now, not a 422.)
            "?surface=playground",
        ],
    )
    async def test_a_value_outside_its_type_is_a_422(self, query):
        """`status` and `surface` are string columns, so an unvalidated value
        would return an empty page - and an empty page reads as "nothing went
        wrong", which is the opposite of what was asked."""
        async with _client(_service()) as client:
            response = await client.get(f"/api/v1/runs{query}")

        assert response.status_code == 422


class TestTheDownRatedMarkerReachesTheRow:
    """The 👎 a run history row draws is a field on the response, set by the
    route from the marker set - so a run somebody rated down says so on the wire,
    and one nobody did says the opposite rather than leaving the client to guess.
    """

    @staticmethod
    def _run() -> AgentRun:
        return AgentRun(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            agent_id=uuid4(),
            surface="web",
            surface_name="web",
            found_nothing=False,
            status="completed",
            input_tokens=10,
            output_tokens=5,
            tool_args_repaired=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            modality="text",
            is_test=False,
            provider="openrouter",
            conversation_id=_CONVERSATION_ID,
        )

    async def test_a_run_rated_down_is_marked_and_an_unrated_one_is_not(self):
        disliked, clean = self._run(), self._run()
        service = _service()
        service.list_runs = AsyncMock(return_value=([disliked, clean], 2))
        service.down_rated_run_ids = AsyncMock(return_value={disliked.id})

        async with _client(service) as client:
            response = await client.get("/api/v1/runs")

        assert response.status_code == 200, response.text
        by_id = {item["id"]: item["down_rated"] for item in response.json()["items"]}
        assert by_id[str(disliked.id)] is True
        assert by_id[str(clean.id)] is False
        assert service.down_rated_run_ids.await_args.args[1] == [disliked.id, clean.id]
        # The vendor and the thread ride the row too: the brand mark keys on
        # one, the open-chat link names the other - absent from the wire, the
        # frontend once built /chat?id=undefined out of the gap.
        assert {item["provider"] for item in response.json()["items"]} == {"openrouter"}
        assert {item["conversation_id"] for item in response.json()["items"]} == {
            str(_CONVERSATION_ID)
        }

    async def test_an_eval_run_in_the_list_names_its_case(self):
        run = AgentRun(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            agent_id=uuid4(),
            surface="eval",
            surface_name="eval",
            found_nothing=False,
            status="completed",
            input_tokens=10,
            output_tokens=5,
            tool_args_repaired=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            is_test=False,
            modality="text",
        )
        web = AgentRun(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            agent_id=uuid4(),
            surface="web",
            surface_name="web",
            found_nothing=False,
            status="completed",
            input_tokens=10,
            output_tokens=5,
            tool_args_repaired=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            is_test=False,
            modality="text",
        )
        link = EvalCaseLinkRead(
            eval_run_id=uuid4(),
            agent_id=run.agent_id,
            case_id=uuid4(),
            dataset_name="refunds",
            case_input="Can I return it?",
        )
        service = _service()
        service.list_runs = AsyncMock(return_value=([run, web], 2))
        service.down_rated_run_ids = AsyncMock(return_value=set())
        evals = MagicMock()
        evals.case_links = AsyncMock(return_value={run.id: link})
        app.dependency_overrides[deps.get_eval_run_service] = lambda: evals
        service.previews = AsyncMock(
            return_value={run.id: "Can I return it?", web.id: "Where is my order?"}
        )
        service.origins = AsyncMock(
            return_value={run.id: RunOriginRead(kind="grader", agent_name="Judge")}
        )

        async with _client(service) as client:
            response = await client.get("/api/v1/runs")

        rows = response.json()["items"]
        assert rows[0]["eval_case"]["case_input"] == "Can I return it?"
        assert rows[1]["eval_case"] is None
        assert rows[0]["origin"]["kind"] == "grader" and rows[1]["origin"] is None
        assert service.origins.await_args.args[1] == [run.id]
        assert evals.case_links.await_args.args[1] == [run.id]
        # The eval case's question is the preview; the chat run's first turn is read.
        assert [row["preview"] for row in rows] == ["Can I return it?", "Where is my order?"]
        reader, run_ids = service.previews.await_args.args
        assert reader.organization_id == _ORGANIZATION_ID and reader.user_id is not None
        assert run_ids == [run.id, web.id]
        assert service.previews.await_args.kwargs["questions"] == {run.id: "Can I return it?"}

    async def test_an_empty_page_asks_for_no_marker_at_all(self):
        """Nothing to mark, so the marker query is skipped rather than asked with
        an empty set - one fewer round trip on the common empty case."""
        service = _service()
        service.down_rated_run_ids = AsyncMock(return_value=set())

        async with _client(service) as client:
            response = await client.get("/api/v1/runs")

        assert response.status_code == 200
        service.down_rated_run_ids.assert_not_awaited()


class TestTheDetailReadCarriesItsNeighbours:
    """`prev_run_id`/`next_run_id` ride the single-run read, like `logfire_url` -
    a detail view walks to its neighbours, a list already is the neighbours."""

    async def test_prev_and_next_ride_the_single_run_read(self):
        run = AgentRun(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            agent_id=uuid4(),
            surface="web",
            surface_name="web",
            found_nothing=False,
            status="completed",
            input_tokens=10,
            output_tokens=5,
            tool_args_repaired=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            modality="text",
            is_test=False,
        )
        prev_id, next_id = uuid4(), uuid4()
        service = _service()
        service.get_run = AsyncMock(return_value=run)
        service.down_rated_run_ids = AsyncMock(return_value=set())
        service.trace_url = AsyncMock(return_value=None)
        service.neighbor_run_ids = AsyncMock(return_value=(prev_id, next_id))

        async with _client(service) as client:
            response = await client.get(f"/api/v1/runs/{run.id}")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["prev_run_id"] == str(prev_id)
        assert body["next_run_id"] == str(next_id)
        assert [(use["name"], use["version"]) for use in body["skills_used"]] == [("returns", 2)]

    async def test_an_eval_run_names_the_case_it_answered(self):
        run = AgentRun(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            agent_id=uuid4(),
            surface="eval",
            surface_name="eval",
            found_nothing=False,
            status="completed",
            input_tokens=10,
            output_tokens=5,
            tool_args_repaired=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            is_test=False,
            modality="text",
        )
        link = EvalCaseLinkRead(
            eval_run_id=uuid4(),
            agent_id=run.agent_id,
            case_id=uuid4(),
            dataset_name="refunds",
            case_input="Can I return it?",
        )
        service = _service()
        service.get_run = AsyncMock(return_value=run)
        service.down_rated_run_ids = AsyncMock(return_value=set())
        service.trace_url = AsyncMock(return_value=None)
        service.neighbor_run_ids = AsyncMock(return_value=(None, None))
        evals = MagicMock()
        evals.case_link = AsyncMock(return_value=link)
        app.dependency_overrides[deps.get_eval_run_service] = lambda: evals

        async with _client(service) as client:
            response = await client.get(f"/api/v1/runs/{run.id}")

        assert response.status_code == 200, response.text
        assert response.json()["eval_case"]["dataset_name"] == "refunds"
        assert response.json()["origin"] is None
        evals.case_link.assert_awaited_once()
        service.origins.assert_awaited_once()


class TestARunSaysWhereItsContinuationGoes:
    async def test_a_run_read_says_whether_it_continues_in_its_chat(self):
        destination = {"bot_id": str(uuid4()), "platform_chat_id": "C1:1.0", "private_chat": False}

        async def read(surface: str) -> dict[str, Any]:
            run = AgentRun(
                id=uuid4(),
                organization_id=_ORGANIZATION_ID,
                agent_id=uuid4(),
                surface=surface,
                surface_name=surface,
                found_nothing=False,
                status="awaiting_approval",
                paused_state={"channel_destination": destination},
                input_tokens=0,
                output_tokens=0,
                tool_args_repaired=0,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost_usd=Decimal("0"),
                cost_is_partial=False,
                modality="text",
                is_test=False,
            )
            service = _service()
            service.get_run = AsyncMock(return_value=run)
            service.down_rated_run_ids = AsyncMock(return_value=set())
            service.trace_url = AsyncMock(return_value=None)
            service.neighbor_run_ids = AsyncMock(return_value=(None, None))
            async with _client(service) as client:
                response = await client.get(f"/api/v1/runs/{run.id}")
            assert response.status_code == 200, response.text
            return response.json()

        assert (await read("slack"))["continues_in_chat"] is True
        assert (await read("web"))["continues_in_chat"] is False


@pytest.mark.parametrize("as_agent", [False, True])
async def test_run_listing_exposes_unlinked_asker_separately_from_publisher_authority(
    as_agent: bool,
) -> None:
    from app.schemas.agent_run import ChatAskerRead

    run = TestTheDownRatedMarkerReachesTheRow._run()
    run.user_id = None if as_agent else uuid4()
    run.channel_identity_id = uuid4()
    run.initiated_by_publisher_fallback = not as_agent
    run.runs_as_agent = as_agent
    run.surface = "mattermost"
    service = _service()
    service.list_runs = AsyncMock(return_value=([run], 1))
    service.down_rated_run_ids = AsyncMock(return_value=set())
    service.run_chat_askers = AsyncMock(
        return_value={run.id: ChatAskerRead(platform="mattermost", name="@participant")}
    )
    service.get_run = AsyncMock(return_value=run)
    service.trace_url = AsyncMock(return_value=None)
    service.neighbor_run_ids = AsyncMock(return_value=(None, None))
    async with _client(service) as client:
        response = await client.get("/api/v1/runs")
        detail = await client.get(f"/api/v1/runs/{run.id}")
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert item["user_id"] == (None if as_agent else str(run.user_id))
    assert item["initiated_by_publisher_fallback"] is not as_agent
    assert item["asked_in_chat"] == {
        "platform": "mattermost",
        "name": "@participant",
        "bot_name": None,
        "handle": None,
    }
    assert detail.status_code == 200, detail.text
    assert detail.json()["asked_in_chat"] == item["asked_in_chat"]
    assert service.run_chat_askers.await_count == 2


async def test_a_run_still_waiting_lists_its_reason_apart_from_failures() -> None:
    run = TestTheDownRatedMarkerReachesTheRow._run()
    run.status = "awaiting_approval"
    run.error = ASK_ALL_OWNER_LOST_CONFIGURATION
    service = _service()
    service.list_runs = AsyncMock(return_value=([run], 1))
    service.down_rated_run_ids = AsyncMock(return_value=set())
    service.run_chat_askers = AsyncMock(return_value={})
    service.get_run = AsyncMock(return_value=run)
    service.trace_url = AsyncMock(return_value=None)
    service.neighbor_run_ids = AsyncMock(return_value=(None, None))
    async with _client(service) as client:
        listed = await client.get("/api/v1/runs")
        detail = await client.get(f"/api/v1/runs/{run.id}")
    assert listed.status_code == 200, listed.text
    assert detail.status_code == 200, detail.text
    [item] = listed.json()["items"]
    for body in (item, detail.json()):
        assert (body["error"], body["waiting_reason"]) == (None, ASK_ALL_OWNER_LOST_CONFIGURATION)
