"""Which surface each entry point stamps on the run it opens.

`agent_runs.surface` answers "where did this come from", and it failed in both
directions at once. `PLAYGROUND` is still unassigned and absent - nothing runs an
agent in a playground yet - so a filter offering it would answer with nothing on
every deployment for ever (#207); `SCHEDULE` was the same until agenticos#44 gave
it a writer, the trigger heartbeat. And `EMBED` did not exist, so an embedded
widget's run was stamped `WEB` while a Mattermost mention fell through a `.get`
default and was recorded as an HTTP API call (#208).

Both are silent: nothing errors, the number lands in the wrong bucket, and every
reader of the column inherits it. Which is why this file asserts the *recorded
value* per entry point rather than that a call was made - the code paths were
already exercised by other tests, and none of them looked at what was written.
"""

import uuid
from contextlib import asynccontextmanager, contextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models.agent_run import RunSurface
from app.services.channels.mentions import _SURFACES

pytestmark = pytest.mark.anyio


class TestEveryMemberIsAssignedBySomething:
    """The rule the enum's docstring states, asserted rather than trusted.

    A value with no writer is a filter that lies, and the last two cost two
    design documents a paragraph each explaining the omission.
    """

    def test_the_vocabulary_is_exactly_the_surfaces_that_exist(self):
        """`proactive` is the platform's own background work for a person (#2301);
        that it is written is proven in `tests/test_proactive.py`. `meeting` is a
        question asked of a meeting bot in a call's chat (#2093), proven in
        `tests/integration/test_meeting_chat.py`. `table` is an agent filling a table
        column's cells (proven in `tests/test_table_column_fills.py`)."""
        assert {surface.value for surface in RunSurface} == {
            "web",
            "embed",
            "api",
            "a2a",
            "slack",
            "telegram",
            "mattermost",
            "teams",
            "sms",
            "email",
            "imessage",
            "whatsapp",
            "discord",
            "matrix",
            "google_chat",
            "schedule",
            "eval",
            "workflow",
            "proactive",
            "follow_ups",
            "meeting",
            "table",
        }

    def test_eval_has_a_writer(self):
        """The system agent runner stamps every judge run `eval` (that it is
        written is proven in `tests/test_system_agent_runner.py`)."""
        assert RunSurface.EVAL.value == "eval"

    def test_playground_is_absent_but_schedule_now_has_a_writer(self):
        """`playground` stays gone - nothing runs an agent in one, so a filter
        offering it would answer with nothing, always. `schedule` is the opposite
        case now: agenticos#44's heartbeat stamps every run it fires, so the
        member earns its place (that it is written is proven in
        `tests/test_agent_triggers.py`)."""
        assert not hasattr(RunSurface, "PLAYGROUND")
        assert RunSurface.SCHEDULE.value == "schedule"

    def test_every_channel_this_router_serves_is_in_the_surface_map(self):
        """The map's `.get(platform, API)` default is what silently recorded a
        Mattermost mention as an HTTP API call. A platform missing here does not
        error; it lands in the wrong bucket."""
        assert set(_SURFACES) == {
            "slack",
            "telegram",
            "mattermost",
            "teams",
            "discord",
            "matrix",
            "google_chat",
            "sms",
            "email",
            "imessage",
            "whatsapp",
        }
        assert _SURFACES["mattermost"] is RunSurface.MATTERMOST


def _one_session() -> Any:
    """A session factory for a test that builds its session with `__new__`.

    `EmbedSession` opens one per turn rather than holding the socket's own, so
    the attribute these tests set is the factory and not a session (#39).
    """

    @asynccontextmanager
    async def factory() -> Any:
        yield MagicMock()

    return factory


@contextmanager
def _a_turn(runner: MagicMock) -> Any:
    """The turn's runner and the rows it reads, mocked at the repository."""
    with (
        patch("app.services.embed_session.AgentRunnerService", return_value=runner),
        patch("app.services.embed_session.conversation_repo") as conversations,
        # The thread the model is told. Read through the service since #49,
        # because where a summary has run that is where the history starts.
        patch("app.services.embed_session.ConversationService") as history,
        patch("app.services.access.member_repo") as members,
    ):
        conversations.get_recent_messages = AsyncMock(return_value=[])
        history.return_value.model_history = AsyncMock(return_value=[])
        yield members


class TestWhatTheEmbeddedWidgetStamps:
    @staticmethod
    def _session(runner: MagicMock) -> Any:
        from app.services.embed_session import EmbedSession

        session = EmbedSession.__new__(EmbedSession)
        session.sessions = _one_session()
        session.embed = MagicMock(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            owner_user_id=None,
            name="Support",
            context=None,
        )
        session.conversation_id = uuid.uuid4()
        session.visitor = "visitor-1"
        session.visitor_key = None
        session._supplied = {}
        return session

    async def test_an_embedded_run_is_recorded_as_embed_and_not_as_web_chat(self):
        """A widget on somebody else's public site and an employee in the
        dashboard are not the same thing to anybody asking how the product is
        used. Stamped `web`, an embedded run was indistinguishable from one."""
        runner = MagicMock(execute=AsyncMock(return_value=("the answer", MagicMock())))
        session = self._session(runner)

        with _a_turn(runner) as members:
            members.get = AsyncMock(return_value=None)
            await session._answer("how do I get a refund?")

        assert runner.execute.await_args.kwargs["surface"] is RunSurface.EMBED


class TestThePreambleGoesOnEveryTurn:
    """The placement note and the supplied block are prepended to every turn,
    not latched to the first.

    A single-page app signs a visitor in on turn 2, so the block the page
    supplies has to reach the agent then - not stay frozen at what turn 1 held.
    And the transcript records only what the visitor said, so the history each
    turn is rebuilt from carries neither the note nor the block: latching them to
    turn 1 sent them to the model once and lost them from turn 2 on. Sent every
    turn they cost the tokens but stay present, and nothing is duplicated because
    history never held them.
    """

    @staticmethod
    def _session(runner: MagicMock) -> Any:
        from app.services.embed_session import EmbedSession

        session = EmbedSession.__new__(EmbedSession)
        session.sessions = _one_session()
        session.embed = MagicMock(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            owner_user_id=None,
            name="Support",
            context="A billing widget",
            context_variables=[{"name": "email", "required": True}],
        )
        session.conversation_id = uuid.uuid4()
        session.visitor = "visitor-1"
        session.visitor_key = None
        session._supplied = {}
        return session

    async def test_a_value_that_arrives_after_turn_one_still_reaches_the_agent(self):
        runner = MagicMock(execute=AsyncMock(return_value=("ok", MagicMock())))
        session = self._session(runner)

        with _a_turn(runner) as members:
            members.get = AsyncMock(return_value=None)

            # Turn 1: not signed in. The placement context goes; the required
            # `email` is missing, so the supplied block is empty.
            await session._answer("hi")
            first = runner.execute.await_args.args[2]

            # Turn 2: the page now knows the visitor's email.
            session._supplied = {"email": "a@b.com"}
            await session._answer("now")
            second = runner.execute.await_args.args[2]

        assert "A billing widget" in first
        assert "a@b.com" not in first
        # The value that only arrived on turn 2 is sent, and the placement context
        # is repeated - it is not in the history the turn is rebuilt from, so
        # sending it once would have lost it here.
        assert "a@b.com" in second
        assert "A billing widget" in second
