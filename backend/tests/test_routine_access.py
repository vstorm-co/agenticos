"""A routine's access review, unit by unit: what each tool gets, and who may choose it.

See `docs/design/routine-access.md`. The service paths that need a database are
in `tests/integration/`.
"""

import itertools
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agents.capabilities import get as capability
from app.agents.spec import AgentSpec, CapabilityBindingSpec, PlatformMcpServerRef
from app.core.audit import set_impersonator
from app.schemas.routine_access import (
    RoutineAccessUpdate,
    RoutineCapabilityToolOption,
    RoutineMcpToolOption,
    RoutinePlatformToolOption,
)
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.routine_tool_keys import (
    MAX_ROUTINE_TOOLS,
    RoutineCapabilityToolKey,
    RoutineCapabilityToolSetting,
    RoutineMcpToolKey,
    RoutineMcpToolSetting,
    RoutinePlatformToolKey,
    RoutinePlatformToolSetting,
)
from app.services import routine_access
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.routine_access import (
    INBOX_FINDING,
    allow_blocked,
    allow_holds,
    capability_tool_options,
    decide,
    decide_delegate,
    default_setting,
    in_console,
    kept,
    platform_tool_options,
    provider_executed,
    routine_effect,
    setting_key,
    settings_of,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _policy(**update: object) -> RoutineSourcePolicy:
    return RoutineSourcePolicy(
        id=uuid4(),
        consented_by=uuid4(),
        reviewed_at=datetime.now(UTC),
        version_id=uuid4(),
        scope_hash="a" * 64,
        spec_hash="b" * 64,
    ).model_copy(update=update)


def _option(*, effect: bool, agent: str = "free") -> RoutineCapabilityToolOption:
    return RoutineCapabilityToolOption(
        capability_id="sandbox",
        capability_name="Sandbox",
        tool_id="execute",
        name="execute",
        effect=effect,
        agent=agent,
    )


def _ctx(role: str = "owner", **update: object) -> Principal:
    from dataclasses import replace

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    return replace(ctx, **update) if update else ctx


def test_each_kind_of_setting_and_option_names_the_same_tool() -> None:
    connection = uuid4()
    capability_key = RoutineCapabilityToolKey(capability_id="sandbox", tool_id="execute")
    mcp_key = RoutineMcpToolKey(connection_id=connection, tool_id="create_issue")
    platform_key = RoutinePlatformToolKey(kind="platform", tool_id="create_task")
    assert setting_key(_option(effect=True)) == capability_key
    assert (
        setting_key(
            RoutineMcpToolOption(
                connection_id=connection,
                tool_id="create_issue",
                name="create_issue",
                account_name="GitHub",
                account_scope="personal",
                effect=True,
                agent="free",
            )
        )
        == mcp_key
    )
    assert (
        setting_key(
            RoutinePlatformToolOption(
                kind="platform",
                tool_id="create_task",
                name="create_task",
                group="tasks",
                effect=True,
                agent="free",
            )
        )
        == platform_key
    )
    policy = _policy(
        tools=(
            RoutineCapabilityToolSetting(**capability_key.model_dump(), setting="off"),
            RoutineMcpToolSetting(**mcp_key.model_dump(), setting="ask"),
            RoutinePlatformToolSetting(**platform_key.model_dump(), setting="allow"),
        )
    )
    assert settings_of(policy) == {capability_key: "off", mcp_key: "ask", platform_key: "allow"}
    # The private builder is the inverse: a key and a value back to a stored setting.
    assert [
        routine_access._setting(key, value) for key, value in settings_of(policy).items()
    ] == list(policy.tools)


@pytest.mark.parametrize(
    ("effect", "agent", "can_allow", "expected"),
    [
        (False, "free", False, "allow"),
        (False, "ask", True, "ask"),
        (True, "free", True, "allow"),
        (True, "free", False, "ask"),
        (True, "ask", True, "ask"),
    ],
)
def test_a_new_review_lets_run_what_the_creator_may_let_run(
    effect: bool, agent: str, can_allow: bool, expected: str
) -> None:
    assert default_setting(_option(effect=effect, agent=agent), can_allow=can_allow) == expected


GRID = list(
    itertools.product(
        ("reviewed", "trust_agent"),
        (False, True),  # grandfathered
        (False, True),  # agent_asks
        (False, True, None),  # effect: read, change, unknown
        (None, "allow", "ask", "off"),
        (False, True),  # can_allow
    )
)


@pytest.mark.parametrize(
    ("mode", "grandfathered", "effect", "setting", "can_allow", "expected"),
    [
        # A reviewed routine: a read runs, a change asks unless allowed and still allowable.
        ("reviewed", False, False, None, True, "run"),
        ("reviewed", False, True, None, True, "ask"),
        ("reviewed", False, None, None, True, "ask"),
        ("reviewed", False, False, "allow", False, "run"),
        ("reviewed", False, True, "allow", True, "consent"),
        ("reviewed", False, True, "allow", False, "ask"),
        ("reviewed", False, None, "allow", True, "ask"),
        ("reviewed", False, False, "ask", True, "ask"),
        ("reviewed", False, True, "off", True, "off"),
        # Migrated from the agent's settings: the agent decides until the review is saved.
        ("reviewed", True, True, None, False, "run"),
        ("reviewed", True, None, "allow", False, "run"),
        ("reviewed", True, True, "ask", True, "ask"),
        # Trusting the agent: only ask and off change anything.
        ("trust_agent", False, True, None, False, "run"),
        ("trust_agent", False, True, "allow", False, "run"),
        ("trust_agent", False, False, "ask", True, "ask"),
        ("trust_agent", False, True, "off", True, "off"),
    ],
)
def test_a_call_does_what_the_routine_and_its_mode_decide(
    mode: str,
    grandfathered: bool,
    effect: bool | None,
    setting: str | None,
    can_allow: bool,
    expected: str,
) -> None:
    assert (
        decide(
            effect=effect,
            setting=setting,  # type: ignore[arg-type]  # parametrized literals
            mode=mode,  # type: ignore[arg-type]  # parametrized literals
            grandfathered=grandfathered,
            can_allow=can_allow,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("mode", "grandfathered", "agent_asks", "effect", "setting", "can_allow"), GRID
)
def test_no_routine_setting_releases_what_the_agent_or_the_routine_holds_back(
    mode: str,
    grandfathered: bool,
    agent_asks: bool,
    effect: bool | None,
    setting: str | None,
    can_allow: bool,
) -> None:
    """Every combination: off refuses, an agent's or the routine's ask asks,
    and only a reviewed allow on a change the creator may still allow runs on
    their standing consent."""
    outcome = decide(
        effect=effect,
        setting=setting,  # type: ignore[arg-type]  # parametrized literals
        mode=mode,  # type: ignore[arg-type]  # parametrized literals
        grandfathered=grandfathered,
        can_allow=can_allow,
        agent_asks=agent_asks,
    )
    if setting == "off":
        assert outcome == "off"
    elif agent_asks or setting == "ask":
        assert outcome == "ask"
    else:
        assert outcome != "off"
    assert (outcome == "consent") == (
        mode == "reviewed"
        and not grandfathered
        and not agent_asks
        and effect is True
        and setting == "allow"
        and can_allow
    )
    if mode == "trust_agent" and setting in (None, "allow") and not agent_asks:
        assert outcome == "run"


@pytest.mark.parametrize(
    ("agent", "effect", "mode", "value", "stored"),
    [
        # The only choice besides off where the agent asks: not a decision.
        ("ask", True, "reviewed", "ask", False),
        ("ask", False, "trust_agent", "ask", False),
        ("ask", True, "reviewed", "off", True),
        # What the mode does anyway is not stored.
        ("free", False, "reviewed", "allow", False),
        ("free", True, "trust_agent", "allow", False),
        ("free", False, "trust_agent", "allow", False),
        # What differs from it is, and so is an Ask first chosen on purpose: whether
        # the tool changes something is worked out again on every call.
        ("free", True, "reviewed", "ask", True),
        ("free", True, "reviewed", "allow", True),
        ("free", False, "reviewed", "ask", True),
        ("free", True, "trust_agent", "ask", True),
        ("free", False, "reviewed", "off", True),
    ],
)
def test_a_review_stores_only_the_creators_decisions(
    agent: str, effect: bool, mode: str, value: str, stored: bool
) -> None:
    assert (
        kept(_option(effect=effect, agent=agent), value, mode)  # type: ignore[arg-type]  # parametrized literals
        is stored
    )


@pytest.mark.parametrize(
    ("mode", "grandfathered", "effect", "delegates", "can_allow", "expected"),
    [
        ("trust_agent", False, True, "ask", False, "run"),
        ("reviewed", False, False, "ask", False, "run"),
        ("reviewed", True, True, "allow", False, "run"),
        ("reviewed", True, True, "ask", True, "ask"),
        ("reviewed", False, None, "allow", True, "ask"),
        ("reviewed", False, True, "allow", False, "ask"),
        ("reviewed", False, True, "allow", True, "consent"),
    ],
)
def test_a_delegates_call_follows_the_routines_one_setting_for_delegates(
    mode: str,
    grandfathered: bool,
    effect: bool | None,
    delegates: str,
    can_allow: bool,
    expected: str,
) -> None:
    assert (
        decide_delegate(
            effect=effect,
            delegates=delegates,  # type: ignore[arg-type]  # parametrized literals
            mode=mode,  # type: ignore[arg-type]  # parametrized literals
            grandfathered=grandfathered,
            can_allow=can_allow,
        )
        == expected
    )


def test_tools_that_change_something_as_a_routine_counts_them() -> None:
    mirage = capability("mirage")
    sandbox = capability("sandbox")
    subagents = capability("subagents")
    tools = {
        (definition.id, tool.id): tool
        for definition in (mirage, sandbox, subagents)
        for tool in definition.tools
    }
    assert routine_effect(mirage, tools[("mirage", "mirage_write_file")], local=False)
    assert not routine_effect(mirage, tools[("mirage", "mirage_read_file")], local=False)
    # Writing a sandbox file is a write only on the creator's own computer.
    assert routine_effect(sandbox, tools[("sandbox", "write_file")], local=True)
    assert not routine_effect(sandbox, tools[("sandbox", "write_file")], local=False)
    assert routine_effect(sandbox, tools[("sandbox", "execute")], local=False)
    # A delegated task may cross a boundary nobody here can inspect.
    assert routine_effect(subagents, tools[("subagents", "task")], local=False)
    assert not routine_effect(subagents, tools[("subagents", "check_task")], local=False)
    assert routine_effect(subagents, tools[("subagents", "send_message_to_subagent")], local=False)


def test_a_provider_executed_tool_is_not_offered_and_a_disabled_capability_offers_nothing() -> None:
    spec = AgentSpec(
        name="Researcher",
        capabilities=[
            CapabilityBindingSpec(id="sandbox", tool_approval={"execute": "required"}),
            CapabilityBindingSpec(id="web_research", config={"method": "native"}),
            CapabilityBindingSpec(id="charts", enabled=False),
        ],
    )
    assert provider_executed(spec) == {
        RoutineCapabilityToolKey(capability_id="web_research", tool_id="web_search")
    }
    options = {option.tool_id: option for option in capability_tool_options(spec, local=False)}
    assert "web_search" not in options
    assert "create_chart" not in options
    assert options["execute"].effect is True and options["execute"].agent == "ask"
    assert options["read_file"].effect is False and options["read_file"].agent == "free"
    assert options["write_file"].effect is False
    local = {option.tool_id: option for option in capability_tool_options(spec, local=True)}
    assert local["write_file"].effect is True


def test_a_search_the_deployment_runs_itself_is_offered() -> None:
    spec = AgentSpec(name="Researcher", capabilities=[CapabilityBindingSpec(id="web_research")])
    assert provider_executed(spec) == set()
    assert [option.tool_id for option in capability_tool_options(spec, local=False)] == [
        "web_search"
    ]


def test_platform_tools_are_offered_only_to_a_routine_acting_as_its_creator() -> None:
    assert platform_tool_options(AgentSpec(name="Plain"), as_creator=True) == []
    spec = AgentSpec(
        name="Operator",
        instructions="Operate the platform.",
        mcp_servers=[PlatformMcpServerRef(account="platform")],
    )
    assert platform_tool_options(spec, as_creator=False) == []
    offered = platform_tool_options(spec, as_creator=True)
    assert offered
    # The routine's own report is never something to turn off.
    assert INBOX_FINDING not in {option.tool_id for option in offered}
    assert any(option.effect for option in offered)
    assert any(not option.effect for option in offered)


@pytest.mark.parametrize(
    "update",
    [
        {"api_key_id": uuid4()},
        {"routine_id": uuid4()},
        {"fired_as_creator": "schedule"},
        {"subject_is_publisher_fallback": True},
    ],
)
async def test_only_a_person_in_the_console_may_let_a_tool_run_freely(update: dict) -> None:
    ctx = _ctx(**update)
    assert not in_console(ctx)
    assert await allow_blocked(AsyncMock(), ctx) == "console"


async def test_an_impersonated_session_is_not_the_person_in_the_console() -> None:
    set_impersonator(uuid4())
    try:
        assert not in_console(_ctx())
    finally:
        set_impersonator(None)
    assert in_console(_ctx())


@pytest.mark.parametrize(
    ("role", "organization", "reason"),
    [
        ("builder", SimpleNamespace(chat_may_waive_approvals=True), "permission"),
        ("owner", None, "organization"),
        ("owner", SimpleNamespace(chat_may_waive_approvals=False), "organization"),
        ("owner", SimpleNamespace(chat_may_waive_approvals=True), None),
    ],
)
async def test_allowing_an_effect_needs_approvals_decide_and_the_organizations_consent(
    monkeypatch: pytest.MonkeyPatch, role: str, organization: object, reason: str | None
) -> None:
    monkeypatch.setattr(
        routine_access.organization_repo, "get_by_id", AsyncMock(return_value=organization)
    )
    assert await allow_blocked(AsyncMock(), _ctx(role)) == reason


@pytest.mark.parametrize(
    ("member", "holds"),
    [
        (None, False),
        (SimpleNamespace(role="builder"), False),
        (SimpleNamespace(role="owner"), True),
    ],
)
async def test_a_creators_allow_holds_at_call_time_only_while_they_still_may(
    monkeypatch: pytest.MonkeyPatch, member: object, holds: bool
) -> None:
    from app.services.authz import principals as principal_mod

    monkeypatch.setattr(principal_mod.member_repo, "get_active", AsyncMock(return_value=member))
    monkeypatch.setattr(
        principal_mod.user_repo,
        "get_by_id",
        AsyncMock(
            return_value=None
            if member is None
            else SimpleNamespace(is_active=True, is_app_admin=False)
        ),
    )
    monkeypatch.setattr(
        routine_access.organization_repo,
        "get_by_id",
        AsyncMock(return_value=SimpleNamespace(chat_may_waive_approvals=True)),
    )
    assert await allow_holds(AsyncMock(), organization_id=uuid4(), user_id=uuid4()) is holds


def test_a_review_names_at_most_the_supported_number_of_tools() -> None:
    setting = RoutineCapabilityToolSetting(
        capability_id="sandbox", tool_id="execute", setting="ask"
    )
    assert len(
        RoutineAccessUpdate(review_token="c" * 64, tools=[setting] * MAX_ROUTINE_TOOLS).tools
    ) == (MAX_ROUTINE_TOOLS)
    with pytest.raises(ValidationError, match="at most"):
        RoutineAccessUpdate(review_token="c" * 64, tools=[setting] * (MAX_ROUTINE_TOOLS + 1))
    with pytest.raises(ValidationError):
        RoutineAccessUpdate(review_token="c" * 64, mode="follow_agent")
