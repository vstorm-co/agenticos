"""What reading a run's transcript decides, at the service layer.
Authorization for a run is the organization's, not the starter's: a colleague
holding `runs:view` reads a run somebody else began. The refusals are what carry
that promise, and their order is the point of the whole issue. Existence is
resolved against the caller's organization *before* the permission is read, so a
run in another tenant reads as absent - the same `NotFoundError`, down to its
`details`, that an id which never existed raises - rather than as forbidden,
which would confirm the id to a stranger. Only once the run is known to be the
caller's organization's does a missing `runs:view` become a 403.
"""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.run_manifest import RunManifest
from app.services import agent_runner
from app.services.agent_runner import AgentRunnerService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio
_ORG = uuid4()


def _ctx(*, role: str, user_id: UUID | None = None) -> Principal:
    return Principal(
        user_id=user_id or uuid4(),
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _run(*, conversation_id: UUID | None = None, owner_id: UUID | None = None) -> MagicMock:
    return MagicMock(
        id=uuid4(),
        conversation_id=conversation_id,
        user_id=owner_id or uuid4(),
        was_in_room=False,
        source_room_ids=None,
    )


async def test_a_colleague_holding_runs_view_reads_a_run_they_did_not_start(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    colleague = uuid4()
    run = _run(conversation_id=uuid4(), owner_id=uuid4())
    message = MagicMock()
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(
        agent_runner.conversation_repo, "get_messages_by_run", AsyncMock(return_value=[message])
    )
    monkeypatch.setattr(
        agent_runner.conversation_repo, "count_messages_by_run", AsyncMock(return_value=1)
    )
    got_run, messages, total = await AgentRunnerService(mock_db_session).get_run_transcript(
        _ctx(role=OrgRoleName.OPERATOR.value, user_id=colleague), run.id
    )
    assert run.user_id != colleague
    assert (got_run, messages, total) == (run, [message], 1)
    assert agent_runner.agent_run_repo.get_run.await_args.kwargs["organization_id"] == _ORG


async def test_the_conversation_scope_reads_the_whole_thread_the_run_sits_in(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    """A convenience, not a reach: every turn a run writes carries its run_id,
    so the thread was already assemblable by iterating its runs' transcripts
    under the same runs:view."""
    run = _run(conversation_id=uuid4())
    thread = [MagicMock(), MagicMock(), MagicMock()]
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(
        agent_runner.conversation_repo,
        "get_messages_by_conversation",
        AsyncMock(return_value=thread),
    )
    monkeypatch.setattr(agent_runner.conversation_repo, "count_messages", AsyncMock(return_value=3))
    _, messages, total = await AgentRunnerService(mock_db_session).get_run_transcript(
        _ctx(role=OrgRoleName.OPERATOR.value), run.id, whole_conversation=True
    )
    assert (messages, total) == (thread, 3)
    call = agent_runner.conversation_repo.get_messages_by_conversation.await_args
    assert call.args[1] == run.conversation_id
    assert call.kwargs["include_tool_calls"] is True


async def test_a_missing_or_foreign_run_is_a_not_found_naming_only_the_id(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    """The 404 body, which cross-tenant and never-existed must share exactly: a
    tenant that could tell a neighbour's run from a fictional one has leaked its
    existence."""
    run_id = uuid4()
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError) as caught:
        await AgentRunnerService(mock_db_session).get_run_transcript(
            _ctx(role=OrgRoleName.OPERATOR.value), run_id
        )
    assert caught.value.message == "Run not found"
    assert caught.value.details == {"run_id": str(run_id)}


@pytest.mark.security
async def test_an_absent_run_is_not_found_before_the_permission_is_read(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    """A caller without `runs:view` asking for a run outside their organization
    gets the same 404 as anyone else, not a 403 - the existence check runs first,
    so the permission never gets to confirm the id."""
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await AgentRunnerService(mock_db_session).get_run_transcript(
            _ctx(role=OrgRoleName.VIEWER.value), uuid4()
        )


async def test_a_caller_without_runs_view_is_refused_once_the_run_is_theirs(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    run = _run(conversation_id=uuid4())
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
    fetch = AsyncMock()
    monkeypatch.setattr(agent_runner.conversation_repo, "get_messages_by_run", fetch)
    with pytest.raises(AuthorizationError) as caught:
        await AgentRunnerService(mock_db_session).get_run_transcript(
            _ctx(role=OrgRoleName.VIEWER.value), run.id
        )
    assert caught.value.details == {"required": [Perm.RUNS_VIEW.value], "run_id": str(run.id)}
    fetch.assert_not_awaited()


async def test_a_run_with_no_conversation_reports_no_transcript(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    """A run started with no conversation has no transcript by construction - the
    runner never writes a turn for one - so the emptiness is reported through a
    null `conversation_id`, and the message read is skipped rather than run to
    confirm a certainty."""
    run = _run(conversation_id=None)
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
    fetch = AsyncMock()
    monkeypatch.setattr(agent_runner.conversation_repo, "get_messages_by_run", fetch)
    got_run, messages, total = await AgentRunnerService(mock_db_session).get_run_transcript(
        _ctx(role=OrgRoleName.OPERATOR.value), run.id
    )
    assert (got_run.conversation_id, messages, total) == (None, [], 0)
    fetch.assert_not_awaited()


class TestReadingWhatTheRunHandedItsModel:
    """The manifest is reached the way the transcript is, and refuses the same way.
    One more refusal of its own: a run with nothing recorded is a 404 rather than
    an empty document. "This run never reached a model" and "this build recorded
    nothing" are different facts, and a panel drawn from an empty record says the
    agent was given no prompt and no tools - which of the runs somebody opens is
    the most misleading thing it could say.
    """

    @pytest.fixture(autouse=True)
    def _historical_agent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(agent_runner.agent_repo, "get", AsyncMock(return_value=None))

    @pytest.mark.security
    async def test_a_run_in_another_tenant_reads_as_absent(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=None))
        with pytest.raises(NotFoundError):
            await AgentRunnerService(mock_db_session).get_run_manifest(
                _ctx(role=OrgRoleName.OWNER.value), uuid4()
            )

    async def test_a_member_without_runs_view_is_refused_rather_than_told_nothing(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=_run()))
        with pytest.raises(AuthorizationError):
            await AgentRunnerService(mock_db_session).get_run_manifest(
                _ctx(role=OrgRoleName.VIEWER.value), uuid4()
            )

    async def test_a_run_that_recorded_nothing_is_absent_not_empty(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=_run()))
        monkeypatch.setattr(
            agent_runner.run_manifest_repo, "get_by_run", AsyncMock(return_value=None)
        )
        with pytest.raises(NotFoundError):
            await AgentRunnerService(mock_db_session).get_run_manifest(
                _ctx(role=OrgRoleName.OWNER.value), uuid4()
            )

    async def test_a_holder_reads_the_record(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        recorded = MagicMock()
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=_run()))
        monkeypatch.setattr(
            agent_runner.run_manifest_repo, "get_by_run", AsyncMock(return_value=recorded)
        )
        got = await AgentRunnerService(mock_db_session).get_run_manifest(
            _ctx(role=OrgRoleName.OWNER.value), uuid4()
        )
        assert got is recorded

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("surface", "kind", "hidden"),
        [
            ("eval", "agent", {"messages"}),
            ("eval", "judge", {"messages", "prompt"}),
            ("web", "agent", set()),
        ],
    )
    async def test_what_a_run_was_sent_from_datasets_needs_every_dataset(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mock_db_session: AsyncMock,
        surface: str,
        kind: str,
        hidden: set[str],
    ) -> None:
        run = MagicMock(id=uuid4(), agent_id=uuid4(), surface=surface)
        monkeypatch.setattr(
            "app.services.room.eval_run_repo.hidden_room_source", AsyncMock(return_value=False)
        )
        sent = [{"parts": [{"content": "What is the refund window?"}]}]
        recorded = RunManifest(
            id=uuid4(),
            run_id=run.id,
            organization_id=_ORG,
            payload={
                "instructions": "What you must know to grade: refunds take 30 days.",
                "system_prompts": ["Dataset: Refunds"],
                "messages": sent,
                "transcript": [{"answer": "30 days"}],
                "code_runs": [{"code": "lookup('refund window')"}],
                "reviews": [{"reviewer": "Checker", "after_request": 1, "steer": "30 days"}],
                "tools": [],
            },
            truncated=False,
        )
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
        monkeypatch.setattr(
            agent_runner.run_manifest_repo, "get_by_run", AsyncMock(return_value=recorded)
        )
        monkeypatch.setattr(
            agent_runner.agent_repo,
            "get",
            AsyncMock(
                return_value=Agent(
                    id=run.agent_id,
                    organization_id=_ORG,
                    owner_user_id=uuid4(),
                    visibility=Visibility.ORG,
                    kind=kind,
                    workflow_id=None,
                )
            ),
        )
        owner = _ctx(role=OrgRoleName.OWNER.value)
        narrow = replace(
            owner, key_scopes=frozenset(p for p in Perm if not p.value.startswith("datasets:"))
        )
        service = AgentRunnerService(mock_db_session)
        got = await service.get_run_manifest(narrow, run.id)
        full = await service.get_run_manifest(owner, run.id)
        assert full is recorded
        assert recorded.payload["messages"] == sent
        if not hidden:
            assert got is recorded
            return
        assert got is not recorded
        assert (got.run_id, got.payload["tools"]) == (run.id, [])
        sent_parts = ("messages", "transcript", "code_runs", "reviews")
        assert [got.payload[part] for part in sent_parts] == [[], [], [], []]
        prompt = (got.payload["instructions"], got.payload["system_prompts"])
        if "prompt" in hidden:
            assert prompt == (None, [])
        else:
            assert prompt == (recorded.payload["instructions"], recorded.payload["system_prompts"])


class TestOpeningAnAttachmentOnSomebodyElsesRun:
    """`/files/{id}` is scoped to the uploader, which is the wrong scope for a run.
    Reading a run is the organization's right rather than its starter's, so the
    attachment cards on a colleague's transcript rendered and every preview
    answered 404 - on the one surface whose job is to say what reached the model.
    What replaces ownership here is the turn: the file is admitted only where it
    hangs on a message of the run's own conversation, which is the reach the
    transcript already grants and no wider.
    """

    async def test_a_colleague_opens_a_file_somebody_else_uploaded(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        run = _run(conversation_id=uuid4(), owner_id=uuid4())
        attachment = MagicMock()
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
        monkeypatch.setattr(
            agent_runner.chat_file_repo, "get_in_conversation", AsyncMock(return_value=attachment)
        )
        got = await AgentRunnerService(mock_db_session).get_run_attachment(
            _ctx(role=OrgRoleName.OPERATOR.value), run.id, uuid4()
        )
        assert got is attachment
        assert agent_runner.chat_file_repo.get_in_conversation.await_args.kwargs == {
            "conversation_id": run.conversation_id
        }

    @pytest.mark.security
    async def test_a_run_in_another_tenant_reads_as_absent(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=None))
        fetch = AsyncMock()
        monkeypatch.setattr(agent_runner.chat_file_repo, "get_in_conversation", fetch)
        with pytest.raises(NotFoundError):
            await AgentRunnerService(mock_db_session).get_run_attachment(
                _ctx(role=OrgRoleName.OWNER.value), uuid4(), uuid4()
            )
        fetch.assert_not_awaited()

    async def test_a_member_without_runs_view_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        run = _run(conversation_id=uuid4())
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
        fetch = AsyncMock()
        monkeypatch.setattr(agent_runner.chat_file_repo, "get_in_conversation", fetch)
        with pytest.raises(AuthorizationError):
            await AgentRunnerService(mock_db_session).get_run_attachment(
                _ctx(role=OrgRoleName.VIEWER.value), run.id, uuid4()
            )
        fetch.assert_not_awaited()

    async def test_a_run_with_no_conversation_has_no_attachment_to_open(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        """A run that wrote no turn carries no file, and the read is skipped rather
        than run to confirm a certainty."""
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=_run()))
        fetch = AsyncMock()
        monkeypatch.setattr(agent_runner.chat_file_repo, "get_in_conversation", fetch)
        with pytest.raises(NotFoundError):
            await AgentRunnerService(mock_db_session).get_run_attachment(
                _ctx(role=OrgRoleName.OWNER.value), uuid4(), uuid4()
            )
        fetch.assert_not_awaited()

    async def test_a_file_on_another_thread_is_absent_rather_than_refused(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> None:
        """The same answer a file that does not exist gets: this route must not
        confirm one to a caller who cannot read the transcript it hangs on."""
        run = _run(conversation_id=uuid4())
        monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
        monkeypatch.setattr(
            agent_runner.chat_file_repo, "get_in_conversation", AsyncMock(return_value=None)
        )
        with pytest.raises(NotFoundError, match="File not found"):
            await AgentRunnerService(mock_db_session).get_run_attachment(
                _ctx(role=OrgRoleName.OWNER.value), run.id, uuid4()
            )


@pytest.mark.security
async def test_channel_asker_metadata_still_requires_run_view_scope(
    mock_db_session: AsyncMock,
) -> None:
    from dataclasses import replace

    ctx = replace(_ctx(role=OrgRoleName.OWNER.value), api_key_id=uuid4(), key_scopes=frozenset())
    with pytest.raises(AuthorizationError):
        await AgentRunnerService(mock_db_session).run_chat_askers(ctx, [uuid4()])
    mock_db_session.execute.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("grant", [None, GrantLevel.USE_ONLY, GrantLevel.READ])
async def test_operational_run_access_does_not_disclose_agent_configuration(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock, grant: GrantLevel | None
) -> None:
    ctx = _ctx(role=OrgRoleName.OPERATOR)
    agent = Agent(
        id=uuid4(),
        organization_id=_ORG,
        owner_user_id=uuid4(),
        visibility=Visibility.ORG,
        workflow_id=None,
    )
    run = _run()
    run.agent_id = agent.id
    run.surface = "web"
    secret = "CONFIGURATION SHOULD STAY PRIVATE"
    recorded = RunManifest(
        id=uuid4(),
        run_id=run.id,
        organization_id=_ORG,
        payload={
            "instructions": secret,
            "system_prompts": [secret],
            "tools": [{"name": secret}],
            "tool_search": {"strategy": secret},
            "settings": {"private": secret},
            "messages": [{"parts": [secret]}],
            "code_runs": [{"code": secret}],
            "reviews": [{"steer": secret}],
            "transcript": [{"content": secret}],
            "future_config": secret,
            "requests": [
                {
                    "index": 0,
                    "duration_ms": 42,
                    "input_tokens": 10,
                    "tool_calls": ["search"],
                    "visible_tool_names": [secret],
                    "future_config": secret,
                }
            ],
        },
        truncated=False,
    )
    monkeypatch.setattr(agent_runner.agent_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(agent_runner.agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(
        agent_runner.run_manifest_repo, "get_by_run", AsyncMock(return_value=recorded)
    )
    monkeypatch.setattr(
        "app.services.authz.shareable.resource_grant_repo.get_level", AsyncMock(return_value=grant)
    )
    result = await AgentRunnerService(mock_db_session).get_run_manifest(ctx, run.id)
    if grant is GrantLevel.READ:
        assert result is recorded
    else:
        assert result.payload["configuration_redacted"] is True
        assert result.payload["requests"][0]["duration_ms"] == 42
        assert result.payload["requests"][0]["tool_calls"] == ["search"]
        assert secret not in str(result.payload)
        assert set(result.payload) == {"configuration_redacted", "requests"}
    assert recorded.payload["instructions"] == secret
