"""Learning a writing preference from a person's edit of a draft (#3959)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName
from app.schemas.draft_correction import DraftCorrectionCreate
from app.services.authz.types import Credential, Execution, Principal
from app.services.memory import corrections as module
from app.services.memory.corrections import DraftCorrectionService
from app.worker.jobs import LearnFromCorrection

pytestmark = pytest.mark.anyio

ORG = uuid4()
PERSON = uuid4()
CONVERSATION = uuid4()
CARD = {
    "title": "Reply to Anna",
    "kind": "email",
    "versions": [{"fields": [{"name": "Body", "text": "Dear Anna,\n\nThanks a lot."}]}],
}


def _ctx(**fields: object) -> Principal:
    fields = dict(fields)
    fields.setdefault("account_is_app_admin", False)
    fields.setdefault("execution", Execution.REQUEST)
    fields.setdefault("credential", Credential.SESSION)
    fields.setdefault("impersonator_id", None)
    fields.setdefault("key_scopes", None)
    fields.setdefault("deployment_admin_granted", False)
    return Principal(
        user_id=PERSON, organization_id=ORG, active_member_role=OrgRoleName.MEMBER.value, **fields
    )


def _run() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        agent_id=uuid4(),
        agent_version_id=uuid4(),
        organization_id=ORG,
        conversation_id=CONVERSATION,
        started_at=None,
        memory_snapshot=None,
    )


class TestFindingTheDraftPart:
    @staticmethod
    async def _edit(
        *, owner=PERSON, args=CARD, run_id=uuid4(), version=0, field=0, run=None
    ) -> module._Edit | None:
        conversation = SimpleNamespace(organization_id=ORG, user_id=owner)
        call = None if args is None else SimpleNamespace(args=args, run_id=run_id)
        with (
            patch.object(
                module.conversation_repo,
                "get_conversation_by_id",
                AsyncMock(return_value=conversation),
            ),
            patch.object(
                module.conversation_repo, "tool_call_in_conversation", AsyncMock(return_value=call)
            ),
            patch.object(module.agent_run_repo, "get_run", AsyncMock(return_value=run)),
        ):
            return await module._edit(
                AsyncMock(),
                organization_id=ORG,
                user_id=PERSON,
                conversation_id=CONVERSATION,
                tool_call_id="call-1",
                version=version,
                field=field,
            )

    async def test_reads_the_part_and_the_run_that_wrote_it(self) -> None:
        run = _run()
        found = await self._edit(run=run)
        assert found is not None
        assert (found.run, found.original) == (run, "Dear Anna,\n\nThanks a lot.")

    @pytest.mark.parametrize(
        "changes",
        [
            {"owner": uuid4()},
            {"args": None},
            {"args": {"title": "x"}},
            {"run_id": None},
            {"version": 1},
            {"field": 1},
            {"run": None},
        ],
    )
    async def test_finds_nothing_beyond_the_persons_own_draft(self, changes: dict) -> None:
        assert await self._edit(**{"run": _run(), **changes}) is None

    async def test_another_organizations_conversation_is_not_found(self) -> None:
        with patch.object(
            module.conversation_repo,
            "get_conversation_by_id",
            AsyncMock(return_value=SimpleNamespace(organization_id=uuid4(), user_id=PERSON)),
        ):
            assert (
                await module._edit(
                    AsyncMock(),
                    organization_id=ORG,
                    user_id=PERSON,
                    conversation_id=CONVERSATION,
                    tool_call_id="c",
                    version=0,
                    field=0,
                )
                is None
            )


class TestWhetherMemoryMayLearn:
    @staticmethod
    async def _may(
        *, eligible=True, spec=None, profile=None, read_by_others=False, erased=False, version=True
    ) -> bool:
        spec = spec if spec is not None else {"capabilities": []}
        with (
            patch.object(module, "_eligible", return_value=eligible),
            patch.object(
                module.agent_repo,
                "get_version",
                AsyncMock(return_value=SimpleNamespace(spec=spec) if version else None),
            ),
            patch.object(module, "_memory_binding", return_value={"personal": True}),
            patch.object(module, "_allows_personal", return_value=True),
            patch.object(
                module.system_agent_repo,
                "get",
                AsyncMock(
                    return_value=profile
                    if profile is not None
                    else SimpleNamespace(enabled=True, model_profile_id=uuid4())
                ),
            ),
            patch.object(module, "_read_by_others", AsyncMock(return_value=read_by_others)),
            patch.object(module, "_erased_since", AsyncMock(return_value=erased)),
        ):
            return await module._may_learn(AsyncMock(), _run())

    async def test_where_automatic_memory_would(self) -> None:
        assert await self._may() is True

    @pytest.mark.parametrize(
        "changes",
        [
            {"eligible": False},
            {"version": False},
            {"profile": SimpleNamespace(enabled=False, model_profile_id=uuid4())},
            {"profile": SimpleNamespace(enabled=True, model_profile_id=None)},
            {"read_by_others": True},
            {"erased": True},
        ],
    )
    async def test_and_nowhere_else(self, changes: dict) -> None:
        assert await self._may(**changes) is False

    async def test_not_without_personal_memory(self) -> None:
        with (
            patch.object(module, "_eligible", return_value=True),
            patch.object(
                module.agent_repo, "get_version", AsyncMock(return_value=SimpleNamespace(spec={}))
            ),
            patch.object(module, "_memory_binding", return_value={"personal": False}),
            patch.object(module, "_allows_personal", return_value=False),
        ):
            assert await module._may_learn(AsyncMock(), _run()) is False


class TestAcceptingAnEdit:
    @staticmethod
    async def _accept(
        ctx: Principal, text: str, *, found=True, may=True, job=True
    ) -> tuple[bool, AsyncMock]:
        enqueue = AsyncMock(return_value=object() if job else None)
        edit = module._Edit(_run(), MagicMock(), "Dear Anna,\n\nThanks a lot.") if found else None
        with (
            patch.object(module, "_edit", AsyncMock(return_value=edit)),
            patch.object(module, "_may_learn", AsyncMock(return_value=may)),
            patch.object(module, "enqueue", enqueue),
        ):
            queued = await DraftCorrectionService(AsyncMock()).accept(
                ctx, CONVERSATION, "call-1", DraftCorrectionCreate(text=text)
            )
        return queued, enqueue

    async def test_an_edit_is_queued_to_be_read(self) -> None:
        queued, enqueue = await self._accept(_ctx(), "Hi Anna, thanks!")

        assert queued is True
        payload = enqueue.await_args.args[2]
        assert isinstance(payload, LearnFromCorrection)
        assert (payload.user_id, payload.tool_call_id, payload.text) == (
            PERSON,
            "call-1",
            "Hi Anna, thanks!",
        )
        # #3959 review: one queued lesson per member, not one per text variant.
        assert enqueue.await_args.kwargs["dedupe_key"] == f"learn-correction:{ORG}:{PERSON}"

    async def test_nothing_is_queued_where_memory_may_not_learn(self) -> None:
        queued, enqueue = await self._accept(_ctx(), "Hi Anna, thanks!", may=False)
        assert queued is False
        enqueue.assert_not_awaited()

    async def test_an_impersonating_administrator_s_edit_teaches_nothing(self) -> None:
        # Codex on #3959: the admin's rewrite would become the member's lasting preference.
        with patch.object(module, "current_impersonator", return_value=uuid4()):
            queued, enqueue = await self._accept(_ctx(), "Hi Anna, thanks!")
        assert queued is False
        enqueue.assert_not_awaited()

    async def test_a_duplicate_is_not_queued_twice(self) -> None:
        queued, _ = await self._accept(_ctx(), "Hi Anna, thanks!", job=False)
        assert queued is False

    async def test_the_drafts_own_text_is_refused(self) -> None:
        with pytest.raises(BadRequestError, match="draft's own"):
            await self._accept(_ctx(), "Dear Anna,   Thanks a lot.  ")

    async def test_a_missing_draft_or_a_key_is_not_found(self) -> None:
        with pytest.raises(NotFoundError):
            await self._accept(_ctx(), "x", found=False)
        with pytest.raises(NotFoundError):
            await self._accept(_ctx(api_key_id=uuid4()), "x")


def _payload() -> LearnFromCorrection:
    return LearnFromCorrection(
        organization_id=ORG,
        user_id=PERSON,
        conversation_id=CONVERSATION,
        tool_call_id="call-1",
        version=0,
        field=0,
        text="Hi Anna, thanks!",
    )


class TestLearning:
    @staticmethod
    async def _learn(
        *,
        lesson: object = None,
        members: tuple = ("ctx", "ctx"),
        may: tuple = (True, True),
        scope: object = SimpleNamespace(scope_key="person-agent"),
        exists: bool = True,
        found: bool = True,
    ) -> tuple[bool, AsyncMock, AsyncMock]:
        db = AsyncMock()
        remember = AsyncMock(return_value=SimpleNamespace(created=True))
        think = AsyncMock(return_value=lesson)
        card = SimpleNamespace(kind="email", title="Reply")
        edit = module._Edit(_run(), card, "Dear Anna") if found else None
        with (
            patch.object(
                module.PrincipalService, "for_deferred_member", AsyncMock(side_effect=list(members))
            ),
            patch.object(module, "_edit", AsyncMock(return_value=edit)),
            patch.object(module, "_may_learn", AsyncMock(side_effect=list(may))),
            patch.object(module.ProactiveThinker, "think", think),
            patch.object(module, "hold_subject", AsyncMock()),
            patch.object(module, "hold_subject_shared", AsyncMock()),
            patch.object(module, "claim_write_scope", return_value=scope),
            patch.object(module, "person_still_exists", AsyncMock(return_value=exists)),
            patch.object(module._claims, "remember", remember),
        ):
            learned = await module.learn(db, _payload())
        return learned, remember, think

    async def test_a_preference_is_remembered_for_the_person_and_agent(self) -> None:
        learned, remember, think = await self._learn(
            lesson=module._Lesson(preference="  Open emails with 'Hi'. ", aspect="greeting")
        )

        assert learned is True
        kwargs = remember.await_args.kwargs
        assert kwargs["statement"] == "Open emails with 'Hi'."
        # One subject per aspect: a greeting learned does not dispute a length.
        assert (kwargs["kind"], kwargs["subject"], kwargs["origin"]) == (
            "preference",
            "writing style: greeting",
            "agent",
        )
        assert '"edited": "Hi Anna, thanks!"' in think.await_args.kwargs["prompt"]
        # The edit is not kept beyond the job, so the run's trace drops it too.
        assert think.await_args.kwargs["keep_messages"] is False

    @pytest.mark.parametrize(
        "changes",
        [
            {"members": (None,)},
            {"found": False},
            {"may": (False,)},
            {"lesson": None},
            {"lesson": module._Lesson(preference=None)},
            {"lesson": module._Lesson(preference="  ")},
        ],
    )
    async def test_nothing_is_learned_before_the_write(self, changes: dict) -> None:
        learned, remember, _ = await self._learn(**changes)
        assert learned is False
        remember.assert_not_awaited()

    @pytest.mark.parametrize(
        "changes",
        [
            {"scope": None},
            {"may": (True, False)},
            {"members": ("ctx", None)},
            {"exists": False},
        ],
    )
    async def test_the_last_checks_still_stop_it(self, changes: dict) -> None:
        learned, remember, _ = await self._learn(
            lesson=module._Lesson(preference="Keep it short."), **changes
        )
        assert learned is False
        remember.assert_not_awaited()


async def test_the_worker_reads_the_edit_in_its_own_session() -> None:
    from contextlib import asynccontextmanager

    from app.worker.tasks import memory_tasks

    db = AsyncMock()

    @asynccontextmanager
    async def session():
        yield db

    learn = AsyncMock(return_value=True)
    with (
        patch.object(memory_tasks, "get_db_context", session),
        patch.object(memory_tasks.corrections, "learn", learn),
    ):
        assert await memory_tasks.learn_from_correction(_payload()) is True
    learn.assert_awaited_once_with(db, _payload())


async def test_the_route_says_whether_a_lesson_was_queued() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.api import deps
    from app.main import app

    service = MagicMock(accept=AsyncMock(return_value=True))
    app.dependency_overrides[deps.get_auth_context] = lambda: _ctx()
    app.dependency_overrides[deps.get_draft_correction_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                f"/api/v1/conversations/{CONVERSATION}/drafts/call-1/corrections",
                json={"version": 0, "field": 0, "text": "Hi Anna"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    assert response.json() == {"lesson_queued": True}
    assert service.accept.await_args.args[1:3] == (CONVERSATION, "call-1")
