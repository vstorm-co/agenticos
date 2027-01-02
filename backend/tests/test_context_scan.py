"""The warning a context file's editor, and the reviewer of a change to it, are shown.

Text that matches an attack pattern is pointed out to whoever may edit the file
or apply the change, and to nobody else. The warning blocks nothing and the
text reads exactly as stored. Every flagged input is a neutral HTML comment.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.core.permissions import OrgRoleName
from app.db.models.context import ContextFile
from app.db.models.context_proposal import ContextProposal
from app.db.models.skill_proposal import ProposalStatus
from app.services import context as context_module
from app.services import context_proposal as proposal_module
from app.services.authz.types import Credential, Decision, Execution, Principal, Reason
from app.services.context import ContextService
from app.services.context_proposal import ContextProposalService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

FLAGGED = "# Glossary\n\nSLA: service level agreement.\n<!-- reviewer note -->"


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
    )


def _file() -> ContextFile:
    return ContextFile(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        name="glossary",
        description="What the words mean.",
        content=FLAGGED,
        format="md",
        mode="inject",
        enabled=True,
        visibility="org",
    )


def _proposal(file: ContextFile, status: str = ProposalStatus.PENDING.value) -> ContextProposal:
    return ContextProposal(
        id=uuid.uuid4(),
        organization_id=file.organization_id,
        context_id=file.id,
        description="What the words mean.",
        content=FLAGGED,
        status=status,
        revision=1,
        evidence=[],
        evidence_dropped=0,
        rationale="",
        expected_effect="",
        created_at=datetime.now(UTC),
    )


class TestTheFilePage:
    @pytest.mark.parametrize("may_edit", [True, False])
    async def test_only_an_editor_reads_the_findings(self, monkeypatch, may_edit):
        monkeypatch.setattr(
            context_module,
            "_authorized",
            AsyncMock(return_value=may_edit),
        )
        file = _file()

        read = await ContextService(AsyncMock()).read(_ctx(), file)

        assert read.content == FLAGGED
        if not may_edit:
            assert read.scan is None
            return
        assert read.scan is not None
        assert [(found.location, found.threat) for found in read.scan.findings] == [
            ("content", "html_comment")
        ]

    @pytest.mark.parametrize(("file_format", "threats"), [("md", ["html_comment"]), ("txt", [])])
    async def test_a_comment_counts_only_in_a_markdown_file(
        self, monkeypatch, file_format, threats
    ):
        monkeypatch.setattr(context_module, "_authorized", AsyncMock(return_value=True))
        file = _file()
        file.format = file_format

        read = await ContextService(AsyncMock()).read(_ctx(), file)

        assert read.scan is not None
        assert [found.threat for found in read.scan.findings] == threats

    async def test_a_file_with_no_description_scans_its_content(self, monkeypatch):
        monkeypatch.setattr(context_module, "_authorized", AsyncMock(return_value=True))
        file = _file()
        file.description = None
        file.content = "Plain words."

        read = await ContextService(AsyncMock()).read(_ctx(), file)

        assert read.scan is not None
        assert read.scan.findings == []


@pytest.fixture
def reviewing(monkeypatch: pytest.MonkeyPatch):
    """A proposal service whose file, agents and reach are stubbed; returns a setter."""
    file = _file()

    async def nowhere(*_args: object, resource_ids: list[uuid.UUID], **_kwargs: object):
        return {resource_id: [] for resource_id in resource_ids}

    monkeypatch.setattr(proposal_module, "agents_using", nowhere)
    monkeypatch.setattr(proposal_module.proposal_reach, "reach", nowhere)
    monkeypatch.setattr(proposal_module.proposal_reach, "reached", AsyncMock(return_value=([], 0)))
    monkeypatch.setattr(ContextService, "get", AsyncMock(return_value=file))
    monkeypatch.setattr(
        proposal_module.context_repo, "get_many", AsyncMock(return_value={file.id: file})
    )

    def setup(
        *, status: str = ProposalStatus.PENDING.value, may_edit: bool = True, file_format="md"
    ):
        file.format = file_format
        proposal = _proposal(file, status)
        monkeypatch.setattr(
            proposal_module.context_proposal_repo, "get", AsyncMock(return_value=proposal)
        )
        monkeypatch.setattr(
            proposal_module.context_proposal_repo,
            "list_for_organization",
            AsyncMock(return_value=[proposal]),
        )

        async def authorize(_self, _ctx, action, _target):
            allowed = may_edit or action is not proposal_module.Action.CONTEXT_EDIT
            return Decision(Reason.ALLOWED if allowed else Reason.MISSING_PERMISSION)

        monkeypatch.setattr(proposal_module.AuthorizationService, "authorize", authorize)

        async def reachable(_self, _ctx, _action, rows):
            if _action is proposal_module.Action.CONTEXT_EDIT and not may_edit:
                return set()
            return {row.id for row in rows}

        monkeypatch.setattr(proposal_module.AuthorizationService, "accessible_ids", reachable)
        return ContextProposalService(AsyncMock()), proposal

    return setup


class TestTheProposedChange:
    async def test_a_reviewer_who_may_apply_reads_the_findings(self, reviewing):
        service, proposal = reviewing()

        read = await service.read(_ctx(), proposal.id)
        [listed] = (await service.list_read(_ctx())).items

        for shown in (read, listed):
            assert shown.content == FLAGGED
            assert shown.scan is not None
            assert [found.threat for found in shown.scan.findings] == ["html_comment"]

    @pytest.mark.parametrize(("file_format", "threats"), [("md", ["html_comment"]), ("json", [])])
    async def test_a_comment_counts_only_in_a_change_to_a_markdown_file(
        self, reviewing, file_format, threats
    ):
        service, proposal = reviewing(file_format=file_format)

        read = await service.read(_ctx(), proposal.id)

        assert read.scan is not None
        assert [found.threat for found in read.scan.findings] == threats

    async def test_a_reader_who_may_not_edit_the_file_reads_none(self, reviewing):
        service, proposal = reviewing(may_edit=False)

        read = await service.read(_ctx(), proposal.id)
        [listed] = (await service.list_read(_ctx())).items

        assert read.scan is None
        assert listed.scan is None
        assert read.content == FLAGGED

    async def test_a_decided_change_carries_none(self, reviewing):
        service, proposal = reviewing(status=ProposalStatus.DISCARDED.value)

        assert (await service.read(_ctx(), proposal.id)).scan is None

    async def test_the_scan_reads_the_redacted_text(self, reviewing, monkeypatch):
        """A finding's excerpt must not carry back a credential the read redacted."""
        monkeypatch.setattr(
            proposal_module,
            "redact_credentials",
            lambda text: ("[redacted]", 1) if text == FLAGGED else (text, 0),
        )
        service, proposal = reviewing()

        read = await service.read(_ctx(), proposal.id)

        assert read.content == "[redacted]"
        assert read.scan is not None
        assert read.scan.findings == []
