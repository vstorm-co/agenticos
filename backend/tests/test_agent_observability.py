"""Per-agent Logfire: whose project a run's traces land in.

The property worth pinning is not that Logfire works - that is Logfire's
problem. It is that an agent with no observability block is left alone, that a
token which has gone missing does not stop the agent running, and that the
write token never leaves the vault path it came in on.
"""

import uuid
from typing import Any
from unittest.mock import MagicMock, patch

from pydantic_ai import Agent as PydanticAgent
from pydantic_ai._run_context import RunContext
from pydantic_ai.models.instrumented import InstrumentationSettings, InstrumentedModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app import __version__
from app.agents.factory import _instrument
from app.agents.observability import (
    auxiliary_model,
    inherited_instrumentation,
    instrument_agent,
    suppress_content,
)
from app.agents.spec import AgentSpec, ObservabilitySpec
from app.core.secret_kinds import ApiKeySecret

MODULE = "app.agents.factory"


def _ctx(*, model: Any, host: PydanticAgent[None, str] | None) -> RunContext[None]:
    return RunContext(deps=None, model=model, usage=RunUsage(), agent=host)


def _host(instrument: InstrumentationSettings | None) -> PydanticAgent[None, str]:
    host = PydanticAgent(TestModel())
    host.instrument = instrument
    return host


class TestAuxiliaryModel:
    """The model a code-built auxiliary agent runs on carries the host's trace
    policy, so an auxiliary call neither leaks content a run keeps out of its
    traces (agenticos#1809) nor lands in a different project than the run's."""

    def test_a_content_free_host_wraps_the_model_in_its_own_settings(self):
        model = TestModel()
        settings = InstrumentationSettings(include_content=False)
        result = auxiliary_model(_ctx(model=model, host=_host(settings)))
        assert isinstance(result, InstrumentedModel)
        assert result.instrumentation_settings is settings
        assert result.wrapped is model

    def test_a_host_routed_to_its_own_project_keeps_that_route_with_content(self):
        """A per-agent exporter traces with content to the client's project; the
        auxiliary call must follow it there rather than fall to the global
        default, which is the operator's project."""
        model = TestModel()
        routed = InstrumentationSettings(include_content=True)
        result = auxiliary_model(_ctx(model=model, host=_host(routed)))
        assert isinstance(result, InstrumentedModel)
        assert result.instrumentation_settings is routed

    def test_a_host_on_the_global_default_leaves_the_model_untouched(self):
        model = TestModel()
        assert auxiliary_model(_ctx(model=model, host=_host(None))) is model

    def test_with_no_host_the_model_is_traced_without_content(self):
        result = auxiliary_model(_ctx(model=TestModel(), host=None))
        assert isinstance(result, InstrumentedModel)
        assert result.instrumentation_settings.include_content is False

    def test_a_non_request_response_model_is_returned_unchanged(self):
        """A realtime model cannot be wrapped and does not run an auxiliary agent,
        so it is handed back as-is for the caller to reject."""
        realtime = object()
        assert auxiliary_model(_ctx(model=realtime, host=None)) is realtime


def _secret(token: str = "pylf_v1_eu_secret") -> ApiKeySecret:
    return ApiKeySecret(api_key=token)


class TestInstrumentation:
    def test_only_the_attached_exporters_project_is_recorded(self):
        token = uuid.uuid4()
        agent = MagicMock()
        route = ObservabilitySpec(token_secret_id=token, organization="acme", project="support")
        spec = AgentSpec(name="Support", observability=route)
        with patch(f"{MODULE}.settings") as config, patch(f"{MODULE}.instrument_agent") as attach:
            config.LOGFIRE_BASE_URL = "https://logfire-eu.pydantic.dev/"
            config.LOGFIRE_ORGANIZATION = "vstorm"
            config.LOGFIRE_PROJECT = "agenticos"
            attach.return_value = True
            assert (
                _instrument(agent, spec, {token: _secret()}, agent_id=None)
                == "https://logfire-eu.pydantic.dev/acme/support"
            )
            unknown = spec.model_copy(
                update={
                    "observability": ObservabilitySpec(token_secret_id=token, organization="acme")
                }
            )
            assert _instrument(agent, unknown, {token: _secret()}, agent_id=None) is None
            attach.return_value = False
            assert (
                _instrument(agent, spec, {token: _secret()}, agent_id=None)
                == "https://logfire-eu.pydantic.dev/vstorm/agenticos"
            )

    def test_an_agent_that_asked_for_nothing_is_left_on_the_deployment_config(self):
        """The default, and the one that must stay free: no per-agent exporter."""
        agent = MagicMock()
        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(agent, AgentSpec(name="a"), {}, agent_id=None)

        instrument.assert_not_called()

    def test_the_agents_own_token_and_environment_are_used(self):
        secret_id = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            observability=ObservabilitySpec(
                token_secret_id=secret_id, service_name="acme-support", environment="production"
            ),
        )
        agent = MagicMock()

        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(agent, spec, {secret_id: _secret()}, agent_id=uuid.uuid4())

        kwargs = instrument.call_args.kwargs
        assert kwargs["token"] == "pylf_v1_eu_secret"
        assert kwargs["service_name"] == "acme-support"
        assert kwargs["environment"] == "production"

    def test_full_content_is_the_default_and_records_everything(self):
        """An agent that says nothing about content traces as it always did."""
        secret_id = uuid.uuid4()
        spec = AgentSpec(name="Support", observability=ObservabilitySpec(token_secret_id=secret_id))

        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(MagicMock(), spec, {secret_id: _secret()}, agent_id=None)

        assert instrument.call_args.kwargs["include_content"] is True

    def test_none_content_instruments_without_message_text(self):
        """`none` is the switch a deployment over health, legal or HR data needs:
        the run still traces its timing and cost, but no prompt, output or tool
        argument reaches the Logfire project (#1413)."""
        secret_id = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            observability=ObservabilitySpec(token_secret_id=secret_id, content="none"),
        )

        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(MagicMock(), spec, {secret_id: _secret()}, agent_id=None)

        assert instrument.call_args.kwargs["include_content"] is False

    def test_the_agent_names_itself_when_no_service_name_was_given(self):
        """A blank service name in Logfire is a project nobody can read."""
        secret_id = uuid.uuid4()
        spec = AgentSpec(name="Support", observability=ObservabilitySpec(token_secret_id=secret_id))

        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(MagicMock(), spec, {secret_id: _secret()}, agent_id=None)

        assert instrument.call_args.kwargs["service_name"] == "Support"

    def test_a_secret_deleted_after_publish_leaves_the_agent_running(self):
        """The alternative is an agent that stops answering because a trace
        destination went away, which is the observability tail wagging the dog."""
        spec = AgentSpec(name="a", observability=ObservabilitySpec(token_secret_id=uuid.uuid4()))

        with patch(f"{MODULE}.instrument_agent") as instrument:
            _instrument(MagicMock(), spec, {}, agent_id=None)

        instrument.assert_not_called()

    def test_none_without_a_token_suppresses_content_on_the_default_tracer(self):
        """The P1 gap: no per-agent token, so no exporter attaches - but the
        deployment instruments Pydantic AI globally with content on, so the run's
        prompts would still reach the operator's project. `none` must pin the
        agent content-free regardless (#1413). This is also the environment-routed
        case, where the token lives on the environment, not the agent."""
        spec = AgentSpec(name="a", observability=ObservabilitySpec(content="none"))

        with (
            patch(f"{MODULE}.instrument_agent") as instrument,
            patch(f"{MODULE}.suppress_content") as suppress,
        ):
            _instrument(MagicMock(), spec, {}, agent_id=None)

        instrument.assert_not_called()
        suppress.assert_called_once()

    def test_none_with_a_deleted_token_still_suppresses_content(self):
        """A token removed after publish leaves no exporter; the agent must not
        fall back to full-content deployment traces."""
        spec = AgentSpec(
            name="a",
            observability=ObservabilitySpec(token_secret_id=uuid.uuid4(), content="none"),
        )

        with (
            patch(f"{MODULE}.instrument_agent") as instrument,
            patch(f"{MODULE}.suppress_content") as suppress,
        ):
            _instrument(MagicMock(), spec, {}, agent_id=None)

        instrument.assert_not_called()
        suppress.assert_called_once()

    def test_none_falls_back_to_suppression_when_the_exporter_fails(self):
        """The per-agent exporter can fail to attach - a bad token, a Logfire
        outage - and content must still be suppressed rather than left to the
        global default."""
        secret_id = uuid.uuid4()
        spec = AgentSpec(
            name="a",
            observability=ObservabilitySpec(token_secret_id=secret_id, content="none"),
        )

        with (
            patch(f"{MODULE}.instrument_agent", return_value=False) as instrument,
            patch(f"{MODULE}.suppress_content") as suppress,
        ):
            _instrument(MagicMock(), spec, {secret_id: _secret()}, agent_id=None)

        instrument.assert_called_once()
        suppress.assert_called_once()

    def test_none_with_a_working_exporter_does_not_also_suppress(self):
        """A per-agent exporter that attaches content-free already overrides the
        global default for this agent, so no second instrumentation is needed."""
        secret_id = uuid.uuid4()
        spec = AgentSpec(
            name="a",
            observability=ObservabilitySpec(token_secret_id=secret_id, content="none"),
        )

        with (
            patch(f"{MODULE}.instrument_agent", return_value=True) as instrument,
            patch(f"{MODULE}.suppress_content") as suppress,
        ):
            _instrument(MagicMock(), spec, {secret_id: _secret()}, agent_id=None)

        instrument.assert_called_once()
        suppress.assert_not_called()

    def test_full_without_a_token_is_left_on_the_deployment_default(self):
        """`full` with no per-agent token is the ordinary agent: the global
        instrumentation handles it, and neither path here fires."""
        spec = AgentSpec(name="a", observability=ObservabilitySpec(content="full"))

        with (
            patch(f"{MODULE}.instrument_agent") as instrument,
            patch(f"{MODULE}.suppress_content") as suppress,
        ):
            _instrument(MagicMock(), spec, {}, agent_id=None)

        instrument.assert_not_called()
        suppress.assert_not_called()


class TestContentReachesLogfire:
    """The content decision has to reach the instrumentation call, not stop at
    the spec: a `none` that the factory reads but never passes on is a promise
    the schema makes and the exporter breaks (#1413)."""

    def test_none_turns_off_content_on_the_instrumentation(self):
        instance = MagicMock()
        # A token unique to this test: the module caches instances per
        # (token, service, environment), so a shared one would reuse a prior
        # test's configure() and never call this mock.
        with patch(
            "app.agents.observability.logfire.configure", return_value=instance
        ) as configure:
            attached = instrument_agent(
                MagicMock(),
                token="pylf_v1_eu_none_case",
                service_name="acme",
                environment="prod",
                include_content=False,
            )

        assert attached is True
        assert configure.call_args.kwargs["service_version"] == __version__
        assert configure.call_args.kwargs["distributed_tracing"] is False
        assert configure.call_args.kwargs["additional_span_processors"]
        assert instance.instrument_pydantic_ai.call_args.kwargs["include_content"] is False

    def test_full_leaves_content_on(self):
        instance = MagicMock()
        with patch("app.agents.observability.logfire.configure", return_value=instance):
            instrument_agent(
                MagicMock(),
                token="pylf_v1_eu_full_case",
                service_name="acme",
                environment="prod",
            )

        assert instance.instrument_pydantic_ai.call_args.kwargs["include_content"] is True

    def test_suppress_content_pins_the_agent_to_content_free_default_tracing(self):
        """Uses the default (deployment) instance, so timing and cost still land
        in the operator's project - only the content is dropped."""
        with patch("app.agents.observability.logfire.instrument_pydantic_ai") as instrument:
            suppress_content(MagicMock())

        assert instrument.call_args.kwargs["include_content"] is False

    def test_suppress_content_swallows_a_failure(self):
        """An agent whose instrumentation cannot attach still answers questions."""
        with patch(
            "app.agents.observability.logfire.instrument_pydantic_ai",
            side_effect=RuntimeError("boom"),
        ):
            suppress_content(MagicMock())  # must not raise


class TestSpec:
    def test_content_defaults_to_full_so_a_stored_spec_is_unchanged(self):
        """Additive with a default: a spec written before the field loads with
        `full` and traces exactly as it did, so no migration is owed."""
        assert ObservabilitySpec().content == "full"
        loaded = AgentSpec.from_yaml("name: Support\nobservability:\n  token_secret_id: null\n")
        assert loaded.observability is not None
        assert loaded.observability.content == "full"

    def test_the_token_is_stored_as_a_reference_never_a_value(self):
        """A spec is exported as YAML into somebody's repository. A write token
        in a checked-in file is a token that has to be rotated."""
        assert "token" not in {
            field for field in ObservabilitySpec.model_fields if field != "token_secret_id"
        }

    def test_an_unknown_key_is_refused(self):
        # `extra="forbid"`, like every other block: a misspelled field that is
        # silently accepted is a setting somebody believes is on.
        import pytest
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            # `project` used to stand in for an unknown key here and is now a real
            # field - where a client's traces can be *read*, which a write token
            # does not say (#206). A plausible wrong name for it is the better
            # example anyway: that is what somebody actually types.
            ObservabilitySpec(project_slug="acme")  # ty: ignore[unknown-argument]

    def test_a_slug_that_would_escape_the_url_is_refused(self):
        """`organization` and `project` are interpolated into a Logfire URL path
        when a run's trace link is built, so a value with a slash or a query
        character would point the link somewhere other than the project. A length
        bound does not stop that; the slug pattern does."""
        import pytest
        from pydantic import ValidationError

        for bad in ["../evil", "acme/prod", "acme?x=1", "Acme Corp", "acme_prod"]:
            with pytest.raises(ValidationError):
                ObservabilitySpec(organization=bad)
            with pytest.raises(ValidationError):
                ObservabilitySpec(project=bad)

    def test_an_ordinary_slug_is_accepted(self):
        spec = ObservabilitySpec(organization="vstorm", project="agenticos-eu")
        assert (spec.organization, spec.project) == ("vstorm", "agenticos-eu")


class TestInheritedInstrumentation:
    def test_an_auxiliary_agent_takes_its_hosts_setting(self):
        settings = InstrumentationSettings(include_content=False)
        host = PydanticAgent(TestModel())
        host.instrument = settings
        assert inherited_instrumentation(host) is settings

    def test_a_host_on_the_global_default_passes_the_default_on(self):
        assert inherited_instrumentation(PydanticAgent(TestModel())) is None

    def test_with_no_host_the_policy_is_the_one_that_cannot_leak(self):
        inherited = inherited_instrumentation(None)
        assert isinstance(inherited, InstrumentationSettings)
        assert inherited.include_content is False
