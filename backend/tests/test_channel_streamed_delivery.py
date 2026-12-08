"""How the router ends a streamed answer, rates an edited one and reacts (#2084)."""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models.agent_run import RunStatus
from app.services.channels.exceptions import PartlyDelivered
from app.services.channels.router import ChannelMessageRouter

pytestmark = pytest.mark.anyio

ROUTER = "app.services.channels.router"
RUN_ID = uuid.uuid4()


def _answered(**overrides: Any) -> MagicMock:
    answered = MagicMock()
    answered.run_id = overrides.get("run_id", RUN_ID)
    answered.status = overrides.get("status", RunStatus.COMPLETED)
    answered.image_png = overrides.get("image_png")
    answered.attachments = overrides.get("attachments", [])
    return answered


def _router() -> tuple[ChannelMessageRouter, AsyncMock]:
    router = ChannelMessageRouter()
    router._send_reply = AsyncMock()  # type: ignore[method-assign]
    return router, router._send_reply


def _streamed(*, continues: Any = True) -> MagicMock:
    streamed = MagicMock(handle="222.2")
    streamed.finish = AsyncMock(
        side_effect=continues if isinstance(continues, Exception) else None,
        return_value=None if isinstance(continues, Exception) else continues,
    )
    return streamed


async def _deliver(
    router: ChannelMessageRouter,
    adapter: MagicMock,
    answered: MagicMock,
    *,
    handle: str | None = None,
    streamed: Any = None,
    rate_answers: bool = True,
    platform: str = "slack",
) -> None:
    with (
        patch(f"{ROUTER}.get_adapter", return_value=adapter),
        patch(f"{ROUTER}.unseal_bot_token", return_value="tok"),
    ):
        await router._deliver(
            MagicMock(id="bot-1", api_base_url=None, rate_answers=rate_answers),
            MagicMock(platform=platform, platform_chat_id="C1:1.1"),
            "the answer",
            answered,
            handle,
            streamed,
        )


class TestAnAnswerNamesItsRun:
    async def test_a_posted_answer_names_its_run(self) -> None:
        router, send_reply = _router()
        await _deliver(router, MagicMock(), _answered())
        assert send_reply.await_args.kwargs["run_id"] == str(RUN_ID)

    async def test_the_streamed_fallback_names_its_run_too(self) -> None:
        router, send_reply = _router()
        await _deliver(
            router, MagicMock(), _answered(), handle="222.2", streamed=_streamed(continues=False)
        )
        assert send_reply.await_args.kwargs["run_id"] == str(RUN_ID)

    async def test_an_answer_with_no_run_names_none(self) -> None:
        router, send_reply = _router()
        await _deliver(router, MagicMock(), _answered(run_id=None))
        assert send_reply.await_args.kwargs["run_id"] is None


class TestAStreamedAnswerEnds:
    async def test_it_ends_with_the_thumbs_for_its_run(self) -> None:
        router, send_reply = _router()
        streamed = _streamed()

        await _deliver(router, MagicMock(), _answered(), streamed=streamed)

        assert streamed.finish.await_args.kwargs == {
            "failed": False,
            "feedback_run_id": str(RUN_ID),
        }
        send_reply.assert_not_awaited()

    async def test_an_answer_that_is_not_what_was_streamed_rewrites_it(self) -> None:
        router, _send = _router()
        adapter = MagicMock(update_reply=AsyncMock())

        await _deliver(router, adapter, _answered(), streamed=_streamed(continues=False))

        assert adapter.update_reply.await_args.args[1].text == "the answer"
        assert adapter.update_reply.await_args.args[2] == "222.2"

    async def test_a_stream_that_would_not_end_has_its_answer_posted_whole(self) -> None:
        router, send_reply = _router()
        files = [MagicMock()]

        await _deliver(
            router,
            MagicMock(),
            _answered(attachments=files),
            streamed=_streamed(continues=RuntimeError("gone")),
        )

        assert send_reply.await_args.args[2] == "the answer"
        assert send_reply.await_args.args[3] == files

    async def test_files_still_follow_a_streamed_answer(self) -> None:
        router, send_reply = _router()

        await _deliver(router, MagicMock(), _answered(image_png=b"png"), streamed=_streamed())

        assert send_reply.await_args.args[2] == ""
        assert send_reply.await_args.kwargs["image_png"] == b"png"

    async def test_an_unfinished_run_offers_nothing_to_rate(self) -> None:
        router, _send = _router()
        streamed = _streamed()

        await _deliver(
            router, MagicMock(), _answered(status=RunStatus.BUDGET_EXCEEDED), streamed=streamed
        )

        assert streamed.finish.await_args.kwargs["feedback_run_id"] is None


class TestABotThatDoesNotAskForRatings:
    async def test_offers_no_thumbs_either_way(self) -> None:
        router, _send = _router()
        streamed = _streamed()
        adapter = MagicMock(update_reply=AsyncMock(), offer_feedback=AsyncMock())

        await _deliver(router, adapter, _answered(), streamed=streamed, rate_answers=False)
        await _deliver(router, adapter, _answered(), handle="h1", rate_answers=False)

        assert streamed.finish.await_args.kwargs["feedback_run_id"] is None
        adapter.offer_feedback.assert_not_awaited()


class TestAnEditedAnswerIsRated:
    async def test_the_thumbs_follow_the_final_edit(self) -> None:
        router, _send = _router()
        adapter = MagicMock(update_reply=AsyncMock(return_value=None), offer_feedback=AsyncMock())

        await _deliver(router, adapter, _answered(), handle="h1")

        assert adapter.offer_feedback.await_args.args[2:] == ("h1", str(RUN_ID))
        assert adapter.offer_feedback.await_args.kwargs == {"bot_id": "bot-1"}

    async def test_the_thumbs_wait_for_a_chart_or_a_file_to_arrive(self) -> None:
        router, send_reply = _router()
        send_reply.return_value = True
        adapter = MagicMock(update_reply=AsyncMock(return_value=None), offer_feedback=AsyncMock())
        order = MagicMock()
        order.attach_mock(send_reply, "send_reply")
        order.attach_mock(adapter.offer_feedback, "offer_feedback")

        await _deliver(router, adapter, _answered(image_png=b"png"), handle="h1")

        assert [call[0] for call in order.mock_calls] == ["send_reply", "offer_feedback"]
        assert send_reply.await_args.args[2] == ""
        assert adapter.offer_feedback.await_args.args[1].text == "the answer"

    async def test_no_thumbs_when_the_chart_or_file_did_not_arrive(self) -> None:
        router, send_reply = _router()
        send_reply.return_value = False
        adapter = MagicMock(update_reply=AsyncMock(return_value=None), offer_feedback=AsyncMock())

        await _deliver(router, adapter, _answered(attachments=[MagicMock()]), handle="h1")

        send_reply.assert_awaited_once()
        adapter.offer_feedback.assert_not_awaited()

    async def test_thumbs_a_platform_refuses_cost_the_answer_nothing(self) -> None:
        router, send_reply = _router()
        adapter = MagicMock(
            update_reply=AsyncMock(return_value=None),
            offer_feedback=AsyncMock(side_effect=RuntimeError("no")),
        )

        await _deliver(router, adapter, _answered(), handle="h1")

        send_reply.assert_not_awaited()


class TestTeamsDeliveryFeedback:
    @pytest.mark.parametrize("handle", [None, "placeholder"])
    async def test_offer_rating_after_full_answer_sent_as_a_new_post(
        self,
        handle: str | None,
    ) -> None:
        adapter = MagicMock(
            update_reply=AsyncMock(side_effect=RuntimeError("placeholder deleted")),
            send_message=AsyncMock(return_value=None),
            offer_feedback=AsyncMock(),
        )

        await _deliver(
            ChannelMessageRouter(), adapter, _answered(), handle=handle, platform="teams"
        )

        adapter.send_message.assert_awaited_once()
        adapter.offer_feedback.assert_awaited_once()
        assert adapter.send_message.await_args.args[1].text == "the answer"
        assert adapter.offer_feedback.await_args.args[2:] == ("", str(RUN_ID))
        assert [call[0] for call in adapter.mock_calls][-2:] == ["send_message", "offer_feedback"]

    async def test_do_not_rate_an_unconfirmed_post(self) -> None:
        adapter = MagicMock(
            send_message=AsyncMock(side_effect=RuntimeError("could not post")),
            offer_feedback=AsyncMock(),
        )

        await _deliver(ChannelMessageRouter(), adapter, _answered(), platform="teams")

        adapter.offer_feedback.assert_not_awaited()

    async def test_do_not_repost_or_rate_a_partial_final_edit(self) -> None:
        adapter = MagicMock(
            update_reply=AsyncMock(side_effect=PartlyDelivered()),
            send_message=AsyncMock(),
            offer_feedback=AsyncMock(),
        )

        await _deliver(
            ChannelMessageRouter(), adapter, _answered(), handle="placeholder", platform="teams"
        )

        adapter.send_message.assert_not_awaited()
        adapter.offer_feedback.assert_not_awaited()


class TestAFailureInAStream:
    async def _fail(self, streamed: MagicMock, adapter: MagicMock) -> AsyncMock:
        router, send_reply = _router()
        with (
            patch(f"{ROUTER}.get_adapter", return_value=adapter),
            patch(f"{ROUTER}.unseal_bot_token", return_value="tok"),
        ):
            await router._post_failure(
                MagicMock(api_base_url=None),
                MagicMock(platform="slack", platform_chat_id="C1:1.1"),
                "222.2",
                "Sorry, something went wrong.",
                streamed,
            )
        return send_reply

    async def test_it_is_ended_as_failed_and_rewritten_as_the_apology(self) -> None:
        streamed = _streamed(continues=False)
        adapter = MagicMock(update_reply=AsyncMock())

        send_reply = await self._fail(streamed, adapter)

        assert streamed.finish.await_args.kwargs == {"failed": True, "feedback_run_id": None}
        assert adapter.update_reply.await_args.args[1].text == "Sorry, something went wrong."
        send_reply.assert_not_awaited()

    async def test_one_that_would_not_end_posts_the_apology(self) -> None:
        send_reply = await self._fail(_streamed(continues=RuntimeError("x")), MagicMock())

        assert send_reply.await_args.args[2] == "Sorry, something went wrong."


class TestTheReaction:
    async def _acknowledge(self, reaction: str | None, adapter: MagicMock) -> None:
        with (
            patch(f"{ROUTER}.get_adapter", return_value=adapter),
            patch(f"{ROUTER}.unseal_bot_token", return_value="tok"),
        ):
            await ChannelMessageRouter()._acknowledge(
                MagicMock(ack_reaction=reaction), MagicMock(platform="slack")
            )

    async def test_a_bot_with_an_emoji_reacts(self) -> None:
        adapter = MagicMock(acknowledge_message=AsyncMock())
        await self._acknowledge("eyes", adapter)
        assert adapter.acknowledge_message.await_args.args[2] == "eyes"

    async def test_a_bot_without_one_does_not(self) -> None:
        adapter = MagicMock(acknowledge_message=AsyncMock())
        await self._acknowledge(None, adapter)
        adapter.acknowledge_message.assert_not_awaited()

    async def test_a_refused_reaction_is_only_logged(self) -> None:
        adapter = MagicMock(acknowledge_message=AsyncMock(side_effect=RuntimeError("no emoji")))
        await self._acknowledge("eyes", adapter)


class TestOpeningAStream:
    async def test_a_platform_that_streams_gets_a_streamed_reply(self) -> None:
        native = MagicMock(handle="222.2")
        adapter = MagicMock(open_answer=AsyncMock(return_value=native))
        with (
            patch(f"{ROUTER}.get_adapter", return_value=adapter),
            patch(f"{ROUTER}.unseal_bot_token", return_value="tok"),
        ):
            streamed = await ChannelMessageRouter()._open_streamed(MagicMock(), MagicMock())
        assert streamed is not None and streamed.handle == "222.2"

    async def test_one_that_does_not_gets_none(self) -> None:
        adapter = MagicMock(open_answer=AsyncMock(return_value=None))
        with (
            patch(f"{ROUTER}.get_adapter", return_value=adapter),
            patch(f"{ROUTER}.unseal_bot_token", return_value="tok"),
        ):
            assert await ChannelMessageRouter()._open_streamed(MagicMock(), MagicMock()) is None
