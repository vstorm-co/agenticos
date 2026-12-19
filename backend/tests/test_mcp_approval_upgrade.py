"""Which stored MCP bindings the operator's step moves to ask before writes."""

from uuid import uuid4

import pytest

from app.agents.spec import OrgMcpServerRef, PersonalMcpServerRef, PlatformMcpServerRef
from app.services.mcp_approval_upgrade import AgentChange, UpgradeReport, runs_changes_unasked

pytestmark = pytest.mark.security

WRITE = {"name": "create_issue", "description": ""}
READ = {"name": "search", "description": "", "read_only": True}


def _org(**fields) -> OrgMcpServerRef:
    return OrgMcpServerRef(connection_id=uuid4(), **{"approval": "none", **fields})


def test_a_binding_that_runs_a_write_unasked_moves():
    assert runs_changes_unasked(_org(), [READ, WRITE])
    assert runs_changes_unasked(
        PersonalMcpServerRef(account="personal", catalog_key="github", approval="none"), None
    )


def test_a_binding_whose_tools_are_not_known_moves():
    assert runs_changes_unasked(_org(), None)
    assert runs_changes_unasked(
        _org(allowed_tools=["a", "b"], tool_approval={"a": "required"}), None
    )


def test_unknown_tools_that_each_have_their_own_approval_stay():
    binding = _org(allowed_tools=["a", "b"], tool_approval={"a": "required", "b": "never"})

    assert not runs_changes_unasked(binding, None)


@pytest.mark.parametrize(
    ("binding", "tools"),
    [
        (_org(approval="writes"), [WRITE]),
        (_org(approval="all"), [WRITE]),
        (_org(allowed_tools=[]), None),
        (_org(allowed_tools=["search"]), [READ, WRITE]),
        (_org(), [READ]),
        (_org(tool_approval={"create_issue": "required"}), [READ, WRITE]),
        (_org(tool_approval={"create_issue": "never"}), [READ, WRITE]),
        (_org(), [{"description": "a tool with no name"}]),
        (PlatformMcpServerRef(account="platform", approval="none"), None),
    ],
    ids=[
        "already-writes",
        "already-all",
        "allows-no-tools",
        "allows-only-reads",
        "server-only-reads",
        "write-asks-on-its-own",
        "write-never-asks-by-choice",
        "nameless-tool",
        "platform-binding",
    ],
)
def test_a_binding_that_would_ask_for_nothing_more_stays(binding, tools):
    assert not runs_changes_unasked(binding, tools)


def test_the_counts_name_nothing():
    report = UpgradeReport(
        organization_id=uuid4(),
        dry_run=False,
        changes=[
            AgentChange(
                agent_id=uuid4(), name="A", bindings=["x", "y"], published=True, routines=["r"]
            ),
            AgentChange(agent_id=uuid4(), name="B", bindings=["z"], private=True),
            AgentChange(agent_id=uuid4(), name="C", bindings=["w"], skipped="refused"),
        ],
    )

    assert report.counts() == {
        "agents": 2,
        "versions": 1,
        "drafts": 1,
        "bindings": 3,
        "private_agents": 1,
        "routines": 1,
        "skipped": 1,
    }
