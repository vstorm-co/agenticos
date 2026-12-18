"""The Pydantic AI Harness `SubAgents` pilot: which runs it takes, and that it behaves like the library.

One delegation engine is piloted behind `HARNESS_SUBAGENTS_PILOT`, for a run whose only
delegate is one pinned, published, read-only agent delegated to synchronously. Everything
else stays on subagents-pydantic-ai, and a parked run resumes on the engine it parked on.
"""

from dataclasses import replace
from typing import Any, Literal
from uuid import uuid4

import pytest
from pydantic_ai import Agent

from app.agents.capabilities.subagents import SubagentsConfig
from app.agents.spec import AgentSpec, CapabilityBindingSpec, OrgMcpServerRef
from app.agents.subagent_runtime import ResolvedSubagent
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.services import agent_runner
from app.services.agent_runner import _delegation_engine, _harness_eligible, _reads_only


def _unbuilt() -> Agent[Any, Any]:
    raise AssertionError("eligibility never builds the delegate")


_DELEGATE = ResolvedSubagent(
    name="researcher",
    description="Looks things up.",
    build=_unbuilt,
    agent_id=uuid4(),
    agent_version_id=uuid4(),
    read_only=True,
)


def _pinned(**overrides: Any) -> ResolvedSubagent:
    return replace(_DELEGATE, **overrides)


def _reader(*capability_ids: str) -> AgentSpec:
    return AgentSpec(
        name="Researcher",
        capabilities=[CapabilityBindingSpec(id=capability_id) for capability_id in capability_ids],
    )


class TestWhichDelegatesReadOnly:
    def test_a_delegate_with_only_reading_tools_reads_only(self) -> None:
        assert _reads_only(_reader("knowledge", "web_fetch"), "none", mcp_tools=False)

    def test_a_delegate_with_no_tools_at_all_reads_only(self) -> None:
        assert _reads_only(_reader(), "none", mcp_tools=False)

    @pytest.mark.parametrize("capability_id", ["artifacts", "sandbox", "browser_use"])
    def test_one_writing_capability_disqualifies_it(self, capability_id: str) -> None:
        assert not _reads_only(_reader("knowledge", capability_id), "none", mcp_tools=False)

    def test_a_disabled_writing_capability_does_not_count(self) -> None:
        spec = AgentSpec(
            name="Researcher",
            capabilities=[
                CapabilityBindingSpec(id="knowledge"),
                CapabilityBindingSpec(id="artifacts", enabled=False),
            ],
        )
        assert _reads_only(spec, "none", mcp_tools=False)

    def test_an_mcp_server_disqualifies_it(self) -> None:
        spec = _reader("knowledge").model_copy(
            update={"mcp_servers": [OrgMcpServerRef(connection_id=uuid4())]}
        )
        assert not _reads_only(spec, "none", mcp_tools=False)

    def test_mcp_tools_resolved_for_it_disqualify_it(self) -> None:
        assert not _reads_only(_reader("knowledge"), "none", mcp_tools=True)

    def test_delegating_further_disqualifies_it(self) -> None:
        assert not _reads_only(_reader("knowledge", "subagents"), "none", mcp_tools=False)

    @pytest.mark.parametrize("workspace", ["parent", "own"])
    def test_any_workspace_disqualifies_it(self, workspace: Literal["parent", "own"]) -> None:
        assert not _reads_only(_reader("knowledge"), workspace, mcp_tools=False)


class TestWhichRunsThePilotTakes:
    def test_one_pinned_read_only_sync_delegate_qualifies(self) -> None:
        assert _harness_eligible(SubagentsConfig(), [_pinned()], None)

    def test_a_delegate_pinned_to_sync_qualifies(self) -> None:
        assert _harness_eligible(SubagentsConfig(), [_pinned(preferred_mode="sync")], None)

    def test_two_delegates_do_not(self) -> None:
        assert not _harness_eligible(SubagentsConfig(), [_pinned(), _pinned(name="writer")], None)

    def test_no_delegate_does_not(self) -> None:
        assert not _harness_eligible(SubagentsConfig(), [], None)

    @pytest.mark.parametrize(
        "delegate",
        [
            pytest.param(_pinned(read_only=False), id="writes"),
            pytest.param(_pinned(agent_id=None, agent_version_id=None), id="inline specialist"),
            pytest.param(_pinned(remote=True), id="another system's agent"),
            pytest.param(_pinned(preferred_mode="async"), id="background"),
            pytest.param(_pinned(preferred_mode="auto"), id="the model chooses"),
        ],
    )
    def test_a_delegate_outside_the_pilot_does_not(self, delegate: ResolvedSubagent) -> None:
        assert not _harness_eligible(SubagentsConfig(), [delegate], None)

    def test_a_discovered_delegate_does_not(self) -> None:
        async def still_allowed() -> None:
            return None

        assert not _harness_eligible(SubagentsConfig(), [_pinned(authorize=still_allowed)], None)

    @pytest.mark.parametrize(
        "config",
        [
            pytest.param(SubagentsConfig(mode="async"), id="background mode"),
            pytest.param(SubagentsConfig(mode="auto"), id="auto mode"),
            pytest.param(SubagentsConfig(allow_questions=True), id="questions"),
            pytest.param(SubagentsConfig(allow_any_agent=True), id="catalog"),
        ],
    )
    def test_a_delegation_policy_outside_the_pilot_does_not(self, config: SubagentsConfig) -> None:
        assert not _harness_eligible(config, [_pinned()], None)


class TestTheEngineARunUses:
    def test_the_library_while_the_pilot_is_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", False)
        assert _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned=None) == "library"

    def test_harness_for_a_qualifying_run_once_it_is_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        assert _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned=None) == "harness"

    def test_the_library_for_a_run_outside_it_even_when_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        engine = _delegation_engine(
            SubagentsConfig(), [_pinned(read_only=False)], None, pinned=None
        )
        assert engine == "library"

    def test_a_run_parked_on_harness_resumes_on_it_after_the_pilot_is_switched_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", False)
        assert (
            _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned="harness") == "harness"
        )

    def test_a_run_parked_on_the_library_resumes_on_it_after_the_pilot_is_switched_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        assert (
            _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned="library") == "library"
        )

    def test_a_run_parked_on_harness_whose_delegation_no_longer_fits_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            _delegation_engine(
                SubagentsConfig(), [_pinned(read_only=False)], None, pinned="harness"
            )
        assert refused.value.details == {"delegation_engine": "harness"}


def test_the_pilot_is_off_by_default() -> None:
    assert type(agent_runner.settings).model_fields["HARNESS_SUBAGENTS_PILOT"].default is False
