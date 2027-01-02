"""Deciding what an agent wrote to a skill.
The refusals carry the feature.
*A change is never applied by the agent that wrote it.* A skill is instructions
every bound agent follows on every run, so an agent editing one directly would be
an agent rewriting what another agent does inside a conversation nobody reviewed.
*A decision is final.* Applying twice bumps a version against a body already
stored; discarding something applied tells a reader it never landed.
*Recording never breaks a run.* It happens in the same `finally` that records what
the run cost, so a name taken since must not replace the run's own outcome.
*One edit session is one proposal.* Three turns refining a checklist should leave
a reviewer one decision, not three copies of it.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    ConcurrentChangeError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.skill_proposal import ProposalStatus, SkillProposal
from app.db.models.skill_version import SkillVersionSource
from app.repositories import (
    resource_grant_repo,
    skill_github_repo,
    skill_proposal_repo,
    skill_repo,
    skill_version_repo,
)
from app.schemas.resource_usage import ProposalDecision
from app.services import proposal_reach
from app.services import skill_proposal as skill_proposal_module
from app.services import skill_proposal as skill_proposals
from app.services.authz import Action, Decision, Principal
from app.services.authz.types import Credential, Execution, Reason
from app.services.skill_check import SkillCheckService
from app.services.skill_proposal import SkillProposalService
from app.services.skill_versions import SkillVersionService
from app.services.skill_workspace import SkillChange
from app.services.skills import SkillService

pytestmark = pytest.mark.anyio
_DECISION = ProposalDecision(revision=1)
_V3 = uuid.uuid4()
"The id of the version the skill is at in these tests, v3, and the proposals' base."
_ROWS: dict[uuid.UUID, MagicMock] = {}


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


def _proposal(**overrides: object) -> MagicMock:
    row = MagicMock(
        id=uuid.uuid4(),
        skill_id=uuid.uuid4(),
        description="How refunds work now.",
        content="Ask for the receipt.",
        resources={},
        status=ProposalStatus.PENDING.value,
        base_version=3,
        base_version_id=_V3,
        fork_id=None,
        authoring_request_id=None,
        source_room_ids=None,
        source=None,
        revision=1,
        created_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    row.name = "refunds"
    for key, value in overrides.items():
        setattr(row, key, value)
    _ROWS[row.id] = row
    return row


def _change(**overrides: object) -> SkillChange:
    fields: dict[str, object] = {
        "name": "refunds",
        "skill_id": uuid.uuid4(),
        "base_version": 3,
        "base_version_id": _V3,
        "description": "How refunds work now.",
        "content": "Ask for the receipt.",
        "resources": {},
    }
    return SkillChange(**{**fields, **overrides})


def _service(monkeypatch) -> SkillProposalService:
    """A service whose skill writes succeed, so the tests are about the decision."""
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    service = SkillProposalService(db)
    skill = MagicMock(id=uuid.uuid4())
    skill.name = "refunds"
    service.skills = MagicMock()
    service.skills.create = AsyncMock(return_value=skill)
    service.skills.update = AsyncMock(return_value=skill)
    service.skills.put_resources = AsyncMock(return_value=[])
    service.skills.drop_resources = AsyncMock(return_value=[])
    service.skills.get = AsyncMock(
        return_value=MagicMock(version=3, latest_version_id=_V3, updated_at=None)
    )
    monkeypatch.setattr(skill_repo, "lock", AsyncMock())
    monkeypatch.setattr(skill_proposal_repo, "decide_if", AsyncMock(side_effect=_decided))
    monkeypatch.setattr(skill_version_repo, "get_versions", AsyncMock(return_value={}))
    monkeypatch.setattr(skill_github_repo, "get_many", AsyncMock(return_value={}))
    # Who may decide a proposal is the integration tests' question; here everybody may.
    monkeypatch.setattr(skill_repo, "get", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(skill_repo, "get_many", AsyncMock(return_value={}))

    # Patch the proposal module's name, not the shared class: SkillService
    # authorizes through the same AuthorizationService object.
    class _ProposalAuthorization:
        authorize = AsyncMock(return_value=Decision(Reason.ALLOWED))
        accessible_ids = AsyncMock(return_value=set())

        def __init__(self, db: object) -> None:
            self.db = db

    monkeypatch.setattr(skill_proposal_module, "AuthorizationService", _ProposalAuthorization)
    monkeypatch.setattr(
        proposal_reach,
        "reach",
        AsyncMock(
            side_effect=lambda *_, resource_ids, **__: {
                resource_id: [] for resource_id in resource_ids
            }
        ),
    )
    return service


async def _decided(db, *, proposal_id, organization_id, revision, status, decided_by):
    """The conditional update, as Postgres answers it for one session."""
    proposal = _ROWS[proposal_id]
    if proposal.status != ProposalStatus.PENDING.value or proposal.revision != revision:
        return None
    proposal.status = status.value
    proposal.decided_by_user_id = decided_by
    return proposal


class TestRecordingWhatARunWrote:
    async def test_a_change_becomes_a_proposal_rather_than_an_edit(self, monkeypatch):
        service = _service(monkeypatch)
        monkeypatch.setattr(
            skill_proposal_repo, "get_pending_for_skill", AsyncMock(return_value=None)
        )
        created = AsyncMock(return_value=_proposal())
        monkeypatch.setattr(skill_proposal_repo, "create", created)
        recorded = await service.record(
            _ctx(), [_change()], agent_id=uuid.uuid4(), conversation_id=uuid.uuid4()
        )
        assert len(recorded) == 1
        assert created.call_args.kwargs["base_version"] == 3
        assert created.call_args.kwargs["base_version_id"] == _V3
        assert created.call_args.kwargs["fork_id"] is None
        service.skills.update.assert_not_called()
        service.skills.create.assert_not_called()

    async def test_a_change_read_from_a_fork_is_proposed_for_that_fork(self, monkeypatch):
        """The line comes from the version the run was given, so an agent on a fork
        proposes to its fork and never to the main line it was not reading."""
        service = _service(monkeypatch)
        fork_id = uuid.uuid4()
        monkeypatch.setattr(
            skill_version_repo,
            "get_versions",
            AsyncMock(return_value={_V3: MagicMock(id=_V3, fork_id=fork_id)}),
        )
        monkeypatch.setattr(
            skill_proposal_repo, "get_pending_for_skill", AsyncMock(return_value=None)
        )
        created = AsyncMock(return_value=_proposal())
        monkeypatch.setattr(skill_proposal_repo, "create", created)
        await service.record(_ctx(), [_change()], agent_id=uuid.uuid4(), conversation_id=None)
        assert created.call_args.kwargs["fork_id"] == fork_id

    async def test_a_change_from_a_fork_with_no_versions_yet_is_for_that_fork(self, monkeypatch):
        """Such a fork serves the main version it started from: the binding names the fork."""
        service = _service(monkeypatch)
        fork_id = uuid.uuid4()
        change = _change()
        monkeypatch.setattr(
            skill_version_repo,
            "get_versions",
            AsyncMock(return_value={_V3: MagicMock(id=_V3, fork_id=None)}),
        )
        monkeypatch.setattr(
            skill_proposal_repo, "get_pending_for_skill", AsyncMock(return_value=None)
        )
        created = AsyncMock(return_value=_proposal())
        monkeypatch.setattr(skill_proposal_repo, "create", created)
        await service.record(
            _ctx(),
            [change],
            agent_id=uuid.uuid4(),
            conversation_id=None,
            forks={change.skill_id: fork_id},
        )
        assert created.call_args.kwargs["fork_id"] == fork_id

    async def test_a_second_turn_replaces_the_pending_proposal(self, monkeypatch):
        """A reviewer asked the same question three times has been given more
        work, not more information."""
        service = _service(monkeypatch)
        pending = _proposal()
        monkeypatch.setattr(
            skill_proposal_repo, "get_pending_for_skill", AsyncMock(return_value=pending)
        )
        replaced = AsyncMock(return_value=pending)
        monkeypatch.setattr(skill_proposal_repo, "replace_body", replaced)
        created = AsyncMock()
        monkeypatch.setattr(skill_proposal_repo, "create", created)
        await service.record(
            _ctx(), [_change(base_version=5)], agent_id=uuid.uuid4(), conversation_id=None
        )
        replaced.assert_awaited_once()
        assert replaced.call_args.kwargs["base_version"] == 5
        assert replaced.call_args.kwargs["base_version_id"] == _V3
        created.assert_not_called()

    async def test_a_proposal_decided_meanwhile_is_left_alone_and_a_new_one_made(self, monkeypatch):
        """A decision that landed between reading the pending proposal and
        rewriting it keeps its record; the turn becomes a proposal of its own."""
        service = _service(monkeypatch)
        monkeypatch.setattr(
            skill_proposal_repo, "get_pending_for_skill", AsyncMock(side_effect=[_proposal(), None])
        )
        monkeypatch.setattr(skill_proposal_repo, "replace_body", AsyncMock(return_value=None))
        fresh = _proposal()
        created = AsyncMock(return_value=fresh)
        monkeypatch.setattr(skill_proposal_repo, "create", created)
        recorded = await service.record(
            _ctx(), [_change()], agent_id=uuid.uuid4(), conversation_id=None
        )
        assert recorded == [fresh]
        created.assert_awaited_once()

    async def test_recording_nothing_writes_no_audit_entry(self, monkeypatch):
        """A run that changed nothing should be indistinguishable from one that
        has no skills, in the log as everywhere else."""
        service = _service(monkeypatch)
        assert await service.record(_ctx(), [], agent_id=uuid.uuid4(), conversation_id=None) == []


class TestApplying:
    async def test_a_proposal_at_the_current_version_updates_the_skill_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        decided = await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_awaited_once()
        assert decided.status == ProposalStatus.APPLIED.value

    async def test_a_skill_the_agent_invented_is_created_rather_than_updated(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal(skill_id=None)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.create.assert_awaited_once()
        service.skills.update.assert_not_called()

    async def test_a_proposal_applies_while_the_skill_is_at_its_version(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal(base_version=3)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        service.skills.get = AsyncMock(return_value=MagicMock(version=3, latest_version_id=_V3))
        monkeypatch.setattr(skill_repo, "lock", AsyncMock())
        decided = await service.apply(_ctx(), proposal.id, _DECISION)
        assert decided.status == ProposalStatus.APPLIED.value

    async def test_a_proposal_for_an_older_version_refuses_to_overwrite(self, monkeypatch):
        """A body reviewed against v3 must not silently replace the v4 somebody wrote."""
        service = _service(monkeypatch)
        proposal = _proposal(base_version=3)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        service.skills.get = AsyncMock(
            return_value=MagicMock(version=4, latest_version_id=uuid.uuid4())
        )
        monkeypatch.setattr(skill_repo, "lock", AsyncMock())
        with pytest.raises(ConcurrentChangeError, match="changed since"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()
        assert proposal.status == ProposalStatus.PENDING.value

    async def test_an_edit_committed_while_waiting_for_the_lock_is_seen(self, monkeypatch):
        """The version is compared after the lock re-reads the row, not before."""
        service = _service(monkeypatch)
        proposal = _proposal(base_version=3)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        skill = MagicMock(version=3, latest_version_id=_V3)
        service.skills.get = AsyncMock(return_value=skill)

        async def edited_meanwhile(_db: object, _skill_id: object) -> MagicMock:
            skill.version = 4
            skill.latest_version_id = uuid.uuid4()
            return skill

        monkeypatch.setattr(skill_repo, "lock", edited_meanwhile)
        with pytest.raises(ConcurrentChangeError, match="now v4"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()

    async def test_a_change_without_a_version_refuses_once_the_skill_was_written_since(
        self, monkeypatch
    ):
        """A workspace change recorded before proposals kept a version has only its age."""
        service = _service(monkeypatch)
        proposal = _proposal(base_version=None, base_version_id=None)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        service.skills.get = AsyncMock(
            return_value=MagicMock(version=7, updated_at=datetime(2026, 10, 2, tzinfo=UTC))
        )
        with pytest.raises(ConcurrentChangeError, match="changed since"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()

    async def test_a_change_without_a_version_applies_onto_a_skill_untouched_since(
        self, monkeypatch
    ):
        service = _service(monkeypatch)
        proposal = _proposal(base_version=None, base_version_id=None)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        service.skills.get = AsyncMock(
            return_value=MagicMock(version=7, updated_at=datetime(2026, 9, 30, tzinfo=UTC))
        )
        decided = await service.apply(_ctx(), proposal.id, _DECISION)
        assert decided.status == ProposalStatus.APPLIED.value

    async def test_a_proposal_from_before_versions_at_an_old_number_is_refused(self, monkeypatch):
        """Versioning recorded only the text a skill had then, as v1, and re-pointed
        the proposals written against it. One left with only a number was written
        against a text that is gone - even when that number is the skill's own now."""
        service = _service(monkeypatch)
        proposal = _proposal(base_version=3, base_version_id=None)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        with pytest.raises(ConcurrentChangeError, match="changed since"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()

    @pytest.mark.parametrize(
        ("request_id", "recorded", "source"),
        [
            (None, None, SkillVersionSource.WORKSPACE),
            (uuid.uuid4(), None, SkillVersionSource.IMPROVE),
            (None, "library", SkillVersionSource.LIBRARY),
        ],
    )
    async def test_the_version_it_makes_says_where_the_change_came_from(
        self, monkeypatch, request_id, recorded, source
    ):
        """An agent's own edit, the assistant's proposal or a library update - History
        tells them apart."""
        service = _service(monkeypatch)
        proposal = _proposal(authoring_request_id=request_id, source=recorded)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        await service.apply(_ctx(), proposal.id, _DECISION)
        assert service.skills.update.await_args.kwargs == {
            "source": source,
            "proposal_id": proposal.id,
        }

    async def test_a_change_with_files_is_one_version_not_two(self, monkeypatch):
        """The text is written without a version, and the files with it record the one."""
        service = _service(monkeypatch)
        proposal = _proposal(resources={"reconcile.py": "print(1)"})
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        await service.apply(_ctx(), proposal.id, _DECISION)
        assert service.skills.update.await_args.kwargs["source"] is None
        assert service.skills.put_resources.await_args.args[2] == [("reconcile.py", b"print(1)")]
        assert service.skills.put_resources.await_args.kwargs == {
            "source": SkillVersionSource.WORKSPACE,
            "proposal_id": proposal.id,
        }

    async def test_a_change_to_a_fork_is_the_forks_next_version(self, monkeypatch):
        """Main is left alone; the fork's version keeps its files, takes the new one, and a
        file the change rewrote keeps the description it had."""
        service = _service(monkeypatch)
        fork = MagicMock(
            id=uuid.uuid4(), latest_version_id=_V3, base_version_id=uuid.uuid4(), archived_at=None
        )
        proposal = _proposal(fork_id=fork.id, resources={"new.md": "two", "kept.md": "four"})
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(skill_version_repo, "get_fork", AsyncMock(return_value=fork))
        latest = MagicMock(
            resources={
                "old.md": {"sha256": "a", "description": None, "size_bytes": 3},
                "kept.md": {"sha256": "b", "description": "When to refund", "size_bytes": 5},
            }
        )
        monkeypatch.setattr(
            skill_version_repo, "get_versions", AsyncMock(return_value={_V3: latest})
        )
        monkeypatch.setattr(skill_version_repo, "put_files", AsyncMock())
        record_fork = AsyncMock()
        monkeypatch.setattr(SkillVersionService, "record_fork", record_fork)
        await service.apply(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()
        service.skills.put_resources.assert_not_called()
        written = record_fork.await_args.kwargs
        assert set(written["resources"]) == {"old.md", "new.md", "kept.md"}
        assert written["resources"]["kept.md"]["description"] == "When to refund"
        assert written["resources"]["new.md"]["description"] is None
        assert written["source"] is SkillVersionSource.WORKSPACE
        assert written["proposal_id"] == proposal.id

    async def test_a_change_to_an_archived_fork_is_refused(self, monkeypatch):
        """An archived fork takes no new version, from a person's edit or an agent's."""
        service = _service(monkeypatch)
        fork = MagicMock(id=uuid.uuid4(), latest_version_id=_V3, archived_at=datetime.now(UTC))
        proposal = _proposal(fork_id=fork.id)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(skill_version_repo, "get_fork", AsyncMock(return_value=fork))
        with pytest.raises(ConflictError, match="archived"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        assert proposal.status == ProposalStatus.PENDING.value

    async def test_the_resources_are_written_too(self, monkeypatch):
        """A skill whose script did not come with it is a skill that no longer
        works, and the agent's change was to the pair."""
        service = _service(monkeypatch)
        proposal = _proposal(resources={"reconcile.py": "print(1)"})
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        await service.apply(_ctx(), proposal.id, _DECISION)
        files = service.skills.put_resources.await_args.args[2]
        assert files == [("reconcile.py", b"print(1)")]

    async def test_a_skill_write_that_fails_fails_the_decision_with_it(self, monkeypatch):
        """The decision and the write are one transaction: a write that fails
        raises through, and rolling it back leaves the proposal pending rather
        than "applied" beside a skill that never moved."""
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        service.skills.update = AsyncMock(side_effect=RuntimeError("gone"))
        with pytest.raises(RuntimeError):
            await service.apply(_ctx(), proposal.id, _DECISION)

    async def test_applying_twice_is_refused(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal(status=ProposalStatus.APPLIED.value)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        with pytest.raises(AlreadyExistsError) as refused:
            await service.apply(_ctx(), proposal.id, _DECISION)
        assert "already applied" in refused.value.message

    async def test_another_organizations_proposal_reads_as_missing(self, monkeypatch):
        """Not "forbidden": a probeable id is how a tenant boundary gets mapped."""
        service = _service(monkeypatch)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=None))
        with pytest.raises(NotFoundError):
            await service.apply(_ctx(), uuid.uuid4(), _DECISION)


class TestDiscarding:
    async def test_the_record_survives_the_refusal(self, monkeypatch):
        """An agent proposing the same edit repeatedly is telling somebody
        something about the skill; a deleted row makes that invisible."""
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(SkillCheckService, "stop_for_proposal", AsyncMock())
        decided = await service.discard(_ctx(), proposal.id, _DECISION)
        assert decided.status == ProposalStatus.DISCARDED.value
        service.skills.update.assert_not_called()

    async def test_discarding_a_decided_proposal_is_refused(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal(status=ProposalStatus.DISCARDED.value)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        with pytest.raises(AlreadyExistsError):
            await service.discard(_ctx(), proposal.id, _DECISION)

    async def test_discarding_one_the_agent_invented_names_no_skill(self, monkeypatch):
        """There is no skill row to attribute it to yet, and the audit entry has
        to say so rather than stringify a `None`."""
        service = _service(monkeypatch)
        proposal = _proposal(skill_id=None)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        decided = await service.discard(_ctx(), proposal.id, _DECISION)
        assert decided.status == ProposalStatus.DISCARDED.value


class TestListing:
    async def test_the_filter_reaches_the_repository(self, monkeypatch):
        service = _service(monkeypatch)
        listed = AsyncMock(return_value=[])
        monkeypatch.setattr(skill_proposal_repo, "list_for_organization", listed)
        monkeypatch.setattr(
            skill_proposals.AuthorizationService, "accessible_ids", AsyncMock(return_value=set())
        )
        ctx = _ctx()
        await service.list_proposals(ctx, status="pending")
        assert listed.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "reader_id": ctx.user_id,
            "status": "pending",
        }

    async def test_a_proposal_is_read_inside_its_organization(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal()
        got = AsyncMock(return_value=proposal)
        monkeypatch.setattr(skill_proposal_repo, "get", got)
        ctx = _ctx()
        assert await service.get(ctx, proposal.id) is proposal
        assert got.await_args.kwargs["organization_id"] == ctx.organization_id


class TestReading:
    def _proposal(self) -> SkillProposal:
        return SkillProposal(
            id=uuid.uuid4(),
            name="refunds",
            description="d",
            content="c",
            resources={},
            status="pending",
            revision=1,
            evidence=[{"run_id": "run-1", "quote": "Thirty days"}],
            evidence_dropped=0,
            rationale="",
            expected_effect="",
            created_at=datetime.now(UTC),
        )

    @pytest.mark.security
    async def test_a_reviewer_without_runs_view_cannot_read_generated_text(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = self._proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(
            skill_proposal_repo, "list_for_organization", AsyncMock(return_value=[proposal])
        )
        member = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        )
        with pytest.raises(AuthorizationError, match="runs:view"):
            await service.read(member, proposal.id)
        assert await service.list_read(member) == []
        shown = await service.list_read(_ctx())
        assert shown[0].evidence == [{"run_id": "run-1", "quote": "Thirty days"}]

    @pytest.mark.parametrize("has_request", [True, False])
    async def test_generated_authoring_content_needs_runs_view_even_without_quotes(
        self, monkeypatch, has_request
    ):
        service = _service(monkeypatch)
        proposal = self._proposal()
        proposal.authoring_request_id = uuid.uuid4() if has_request else None
        proposal.evidence = []
        proposal.content = "Private content copied into the proposed skill"
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(
            skill_proposal_repo, "list_for_organization", AsyncMock(return_value=[proposal])
        )
        member = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        )
        with pytest.raises(AuthorizationError, match="runs:view"):
            await service.read(member, proposal.id)
        assert await service.list_read(member) == []
        assert (await service.read(_ctx(), proposal.id)).content == proposal.content


class TestTheReviewersWarning:
    """A pending change warns its reviewer of text that matches an attack pattern,
    read from the text as shown - credentials already redacted - and blocks nothing."""

    def _proposal(self, status: str = "pending") -> SkillProposal:
        return SkillProposal(
            id=uuid.uuid4(),
            name="refunds",
            description="How refunds work.",
            content="Ask for the receipt.\n<!-- reviewer note -->",
            resources={"templates/page.html": "<!-- layout -->", "notes.md": "plain"},
            status=status,
            revision=1,
            evidence=[],
            evidence_dropped=0,
            rationale="",
            expected_effect="",
            created_at=datetime.now(UTC),
        )

    async def test_a_pending_change_carries_its_findings(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = self._proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))

        read = await service.read(_ctx(), proposal.id)

        assert read.scan is not None
        assert [(found.location, found.threat) for found in read.scan.findings] == [
            ("SKILL.md", "html_comment")
        ]
        assert read.content == proposal.content

    async def test_the_list_scans_nothing_and_opening_a_change_scans_it(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = self._proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(
            skill_proposal_repo, "list_for_organization", AsyncMock(return_value=[proposal])
        )
        scans = AsyncMock(wraps=skill_proposal_module.scan_off_loop)
        monkeypatch.setattr(skill_proposal_module, "scan_off_loop", scans)

        listed = await service.list_read(_ctx())

        assert [item.scan for item in listed] == [None]
        assert scans.await_count == 0
        opened = await service.read(_ctx(), proposal.id)
        assert opened.scan is not None
        assert opened.scan.findings
        assert scans.await_count == 1

    async def test_a_decided_change_carries_none(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = self._proposal(status=ProposalStatus.APPLIED.value)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))

        assert (await service.read(_ctx(), proposal.id)).scan is None

    @pytest.mark.security
    async def test_the_scan_reads_the_redacted_text(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = self._proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        seen: list[str] = []
        real_scan = skill_proposal_module.scan_off_loop

        async def recording(parts):
            parts = list(parts)
            seen.extend(part.text for part in parts)
            return await real_scan(parts)

        monkeypatch.setattr(skill_proposal_module, "scan_off_loop", recording)
        monkeypatch.setattr(
            skill_proposal_module,
            "redact_credentials",
            lambda text: ("[redacted]", 1) if text == proposal.description else (text, 0),
        )

        await service.read(_ctx(), proposal.id)

        assert "[redacted]" in seen
        assert proposal.description not in seen


class TestRevision:
    """A decision names the revision the reviewer read; a newer run, or a decision
    made first, leaves nothing for it to decide."""

    async def test_a_decision_on_an_older_revision_is_refused_before_anything_is_written(
        self, monkeypatch
    ):
        service = _service(monkeypatch)
        proposal = _proposal(revision=3)
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        for decide in (service.apply, service.discard):
            with pytest.raises(ConcurrentChangeError, match="changed since you opened it"):
                await decide(_ctx(), proposal.id, ProposalDecision(revision=2))
        service.skills.update.assert_not_called()
        assert proposal.status == ProposalStatus.PENDING.value

    async def test_the_decision_that_loses_the_race_is_refused(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(skill_proposal_repo, "decide_if", AsyncMock(return_value=None))
        with pytest.raises(ConcurrentChangeError, match="Review the new version"):
            await service.apply(_ctx(), proposal.id, _DECISION)
        with pytest.raises(ConcurrentChangeError, match="Review the new version"):
            await service.discard(_ctx(), proposal.id, _DECISION)
        service.skills.update.assert_not_called()

    async def test_only_proposals_the_caller_may_decide_are_listed(self, monkeypatch):
        """A proposal for a skill the caller may not edit is somebody else's decision,
        and its body somebody else's draft (#2422); a new skill's is anyone's here."""
        service = _service(monkeypatch)
        mine, theirs, new = (_proposal(), _proposal(), _proposal(skill_id=None))
        monkeypatch.setattr(
            skill_proposal_repo,
            "list_for_organization",
            AsyncMock(return_value=[mine, theirs, new]),
        )
        skills = {mine.skill_id: MagicMock(), theirs.skill_id: MagicMock()}
        got_many = AsyncMock(return_value=skills)
        monkeypatch.setattr(skill_repo, "get_many", got_many)
        editable = AsyncMock(return_value={mine.skill_id})
        monkeypatch.setattr(skill_proposals.AuthorizationService, "accessible_ids", editable)
        ctx = _ctx()
        assert await service.list_proposals(ctx) == [mine, new]
        assert sorted(got_many.await_args.args[1]) == sorted(skills)
        assert list(editable.await_args.args[2]) == list(skills.values())
        assert editable.await_args.args[1] is Action.SKILLS_EDIT

    @pytest.mark.parametrize("action", ["get", "apply", "discard"])
    async def test_a_proposal_for_a_skill_the_caller_cannot_edit_reads_as_missing(
        self, monkeypatch: pytest.MonkeyPatch, action: Literal["get", "apply", "discard"]
    ) -> None:
        """Applying and discarding read it the same way, so neither is reachable either."""
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        resolve = AsyncMock(return_value=Decision(Reason.NOT_ADMITTED))
        monkeypatch.setattr(skill_proposals.AuthorizationService, "authorize", resolve)
        with pytest.raises(NotFoundError) as refused:
            if action == "get":
                await service.get(_ctx(), proposal.id)
            elif action == "apply":
                await service.apply(_ctx(), proposal.id, _DECISION)
            else:
                await service.discard(_ctx(), proposal.id, _DECISION)
        assert refused.value.details == {"proposal_id": str(proposal.id)}
        assert resolve.await_args.args[1] is Action.SKILLS_EDIT
        service.skills.update.assert_not_called()

    async def test_a_proposal_whose_skill_is_gone_reads_as_missing(self, monkeypatch):
        service = _service(monkeypatch)
        proposal = _proposal()
        monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
        monkeypatch.setattr(skill_repo, "get", AsyncMock(return_value=None))
        with pytest.raises(NotFoundError):
            await service.get(_ctx(), proposal.id)


@pytest.mark.security
@pytest.mark.parametrize("permission", [Perm.SKILLS_EDIT, Perm.SKILLS_CREATE])
async def test_proposed_new_skills_need_creation_rights_before_any_write(
    monkeypatch: pytest.MonkeyPatch, permission: Perm
) -> None:
    service = _service(monkeypatch)
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.RUNS_VIEW, Scope.ALL), (permission, Scope.ALL)),
    )
    proposal = _proposal(skill_id=None)
    monkeypatch.setattr(
        skill_proposal_repo, "list_for_organization", AsyncMock(return_value=[proposal])
    )
    monkeypatch.setattr(skill_repo, "get_many", AsyncMock(return_value={}))
    monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
    if permission is Perm.SKILLS_CREATE:
        assert await service.list_proposals(ctx) == [proposal]
        assert await service.get(ctx, proposal.id) is proposal
    else:
        assert await service.list_proposals(ctx) == []
        with pytest.raises(NotFoundError):
            await service.apply(ctx, proposal.id, _DECISION)
        with pytest.raises(NotFoundError):
            await service.discard(ctx, proposal.id, _DECISION)
        service.skills.create.assert_not_awaited()


@pytest.mark.security
async def test_create_permission_covers_proposed_files_but_not_subsequent_edits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(monkeypatch)
    service.skills = SkillService(service.db)
    audit = AsyncMock()
    monkeypatch.setattr("app.services.skills.record_audit", audit)
    monkeypatch.setattr(skill_proposal_module, "record_audit", audit)
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.RUNS_VIEW, Scope.ALL), (Perm.SKILLS_CREATE, Scope.ALL)),
    )
    path = "references/amounts.txt"
    proposal = _proposal(skill_id=None, resources={path: "50 zł\n"})
    skill = MagicMock(
        id=uuid.uuid4(), organization_id=ctx.organization_id, owner_user_id=ctx.user_id
    )
    skill.name = proposal.name
    monkeypatch.setattr(skill_proposal_repo, "get", AsyncMock(return_value=proposal))
    monkeypatch.setattr(skill_repo, "get_by_name", AsyncMock(return_value=None))
    monkeypatch.setattr(skill_repo, "create", AsyncMock(return_value=skill))
    monkeypatch.setattr(skill_repo, "get", AsyncMock(return_value=skill))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    monkeypatch.setattr(skill_repo, "get_resource_by_name", AsyncMock(return_value=None))
    write = AsyncMock()
    write.return_value.name = path
    monkeypatch.setattr(skill_repo, "create_resource", write)
    record = AsyncMock()
    monkeypatch.setattr(service.skills.versions, "record_main", record)
    monkeypatch.setattr(service.skills, "_changed", AsyncMock())

    decided = await service.apply(ctx, proposal.id, _DECISION)

    assert decided.status == ProposalStatus.APPLIED.value
    assert [entry.kwargs["action"] for entry in audit.await_args_list] == [
        "skill.created",
        "skill.resources_uploaded",
        "skill.change_applied",
    ]
    write.assert_awaited_once_with(
        service.db,
        skill_id=skill.id,
        name=path,
        description=None,
        content="50 zł\n",
        encoding="utf8",
    )
    record.assert_awaited_once_with(
        ctx, skill, source=SkillVersionSource.WORKSPACE, proposal_id=proposal.id
    )
    with pytest.raises(NotFoundError):
        await service.skills.put_resources(ctx, skill.id, [(path, b"changed")])
    write.assert_awaited_once()
