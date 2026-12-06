"""Thumbs under a channel answer become the presser's rating of it (#2084)."""

import uuid
from contextlib import ExitStack
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.channels.base import FeedbackComment, IncomingPress, feedback_value
from app.services.channels.feedback import ChannelFeedback, FeedbackOutcome
from app.worker.background.channel import (
    process_channel_press,
    process_feedback_comment,
    process_teams_feedback_comment,
    sender_language,
)

pytestmark = pytest.mark.anyio

MODULE = "app.services.channels.feedback"
I18N = "app.services.channels.i18n"
WORKER = "app.worker.background.channel"
BOT_ID = uuid.uuid4()
RUN_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


def _press(value: str | None = None) -> IncomingPress:
    return IncomingPress(
        platform="slack",
        bot_id=str(BOT_ID),
        platform_user_id="U1",
        platform_chat_id="C1",
        value=value if value is not None else feedback_value(str(RUN_ID), helpful=True),
    )


class _World:
    """Every lookup the rating makes, answering the happy path unless told otherwise."""

    def __init__(self) -> None:
        self.bot = MagicMock(id=BOT_ID, organization_id=uuid.uuid4(), is_active=True)
        self.run = MagicMock(id=RUN_ID)
        self.answer = MagicMock(id=uuid.uuid4(), role="assistant")
        self.ctx = MagicMock(user_id=USER_ID)
        self.locale: str | None = None
        self.existing: Any = None
        self.adapter = MagicMock(
            settle_feedback=AsyncMock(), acknowledge=AsyncMock(), ask_feedback_comment=AsyncMock()
        )

    def patches(self) -> list[Any]:
        return [
            patch(f"{MODULE}.channel_bot_repo.get_for_inbound", AsyncMock(return_value=self.bot)),
            patch(f"{MODULE}.agent_run_repo.get_run", AsyncMock(return_value=self.run)),
            patch(f"{MODULE}.linked_member", AsyncMock(return_value=self.ctx)),
            patch(
                f"{MODULE}.conversation_repo.get_messages_by_run",
                AsyncMock(return_value=[MagicMock(role="user"), self.answer]),
            ),
            patch(
                f"{MODULE}.rating_repo.get_rating_by_message_and_user",
                AsyncMock(return_value=self.existing),
            ),
            patch(f"{MODULE}.rating_repo.create_rating", AsyncMock()),
            patch(f"{MODULE}.rating_repo.update_rating", AsyncMock()),
            patch(f"{MODULE}.rating_repo.comment_on_downvote", AsyncMock()),
            patch(f"{MODULE}.get_adapter", return_value=self.adapter),
            patch(f"{MODULE}.unseal_bot_token", return_value="xoxb"),
            patch(
                f"{I18N}.channel_identity_repo.get_by_platform_user",
                AsyncMock(return_value=MagicMock(user_id=USER_ID)),
            ),
            patch(
                f"{I18N}.user_repo.get_by_id",
                AsyncMock(return_value=MagicMock(locale=self.locale)),
            ),
        ]


async def _rate(world: _World, press: IncomingPress) -> tuple[bool, dict[str, Any]]:
    mocks: dict[str, Any] = {}
    patches = world.patches()
    for one in patches:
        mocks[one.attribute] = one.start()
    try:
        return await ChannelFeedback(MagicMock()).rate(press), mocks
    finally:
        for one in patches:
            one.stop()


async def _comment(world: _World, comment: FeedbackComment) -> tuple[bool, dict[str, Any]]:
    mocks: dict[str, Any] = {}
    patches = world.patches()
    for one in patches:
        mocks[one.attribute] = one.start()
    try:
        return await ChannelFeedback(MagicMock()).comment(comment), mocks
    finally:
        for one in patches:
            one.stop()


def _said(text: str = "Wrong dates", run: str | None = None) -> FeedbackComment:
    return FeedbackComment(
        platform="slack",
        bot_id=str(BOT_ID),
        platform_user_id="U1",
        run_id=run if run is not None else str(RUN_ID),
        text=text,
    )


@pytest.mark.parametrize(("bot", "said_in"), [(MagicMock(platform="slack"), "fr"), (None, "de")])
async def test_a_chat_accounts_language_is_its_linked_members(bot: Any, said_in: str) -> None:
    with (
        patch(f"{WORKER}.get_db_context") as db_context,
        patch(f"{WORKER}.channel_bot_repo.get_for_inbound", AsyncMock(return_value=bot)),
        patch(
            f"{I18N}.channel_identity_repo.get_by_platform_user",
            AsyncMock(return_value=MagicMock(user_id=USER_ID)),
        ),
        patch(f"{I18N}.user_repo.get_by_id", AsyncMock(return_value=MagicMock(locale="fr"))),
    ):
        db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        db_context.return_value.__aexit__ = AsyncMock(return_value=False)
        assert await sender_language(str(BOT_ID), "slack", "U1", "de") == said_in


async def test_a_language_that_cannot_be_looked_up_keeps_what_was_reported() -> None:
    with patch(f"{WORKER}.get_db_context", side_effect=RuntimeError("database down")):
        assert await sender_language(str(BOT_ID), "discord", "1", "fr") == "fr"


async def test_a_press_is_acknowledged_before_its_pressers_language_is_looked_up() -> None:
    """Telegram keeps the button spinning until told, whatever the lookup does."""
    world = _World()
    patches = [
        *world.patches(),
        patch(f"{I18N}.user_repo.get_by_id", AsyncMock(side_effect=RuntimeError("down"))),
    ]
    with ExitStack() as stack:
        for one in patches:
            stack.enter_context(one)
        with pytest.raises(RuntimeError):
            await ChannelFeedback(MagicMock()).rate(_press())

    world.adapter.acknowledge.assert_awaited_once()


async def test_a_thumbs_up_is_the_presser_s_rating_of_the_run_s_answer() -> None:
    world = _World()

    rated, mocks = await _rate(world, _press())

    assert rated
    assert mocks["create_rating"].await_args.kwargs == {
        "message_id": world.answer.id,
        "user_id": USER_ID,
        "rating": 1,
        "comment": None,
    }
    world.adapter.settle_feedback.assert_awaited_once()


async def test_pressing_again_changes_the_rating_rather_than_adding_one() -> None:
    world = _World()
    world.existing = MagicMock(rating=1, comment=None)

    rated, mocks = await _rate(world, _press(feedback_value(str(RUN_ID), helpful=False)))

    assert rated
    mocks["create_rating"].assert_not_awaited()
    assert mocks["update_rating"].await_args.kwargs == {"new_rating": -1, "comment": None}


async def test_a_thumbs_down_asks_what_was_wrong() -> None:
    world = _World()

    await _rate(world, _press(feedback_value(str(RUN_ID), helpful=False)))

    assert world.adapter.ask_feedback_comment.await_args.args[2] == str(RUN_ID)


@pytest.mark.parametrize(("chosen", "answered_in"), [("fr", "fr"), (None, "en")])
async def test_the_vote_is_answered_in_the_pressers_console_language(
    chosen: str | None, answered_in: str
) -> None:
    world = _World()
    world.locale = chosen

    await _rate(world, _press(feedback_value(str(RUN_ID), helpful=False)))

    assert world.adapter.settle_feedback.await_args.args[1].locale == answered_in
    assert world.adapter.ask_feedback_comment.await_args.args[1].locale == answered_in


async def test_a_teams_feedback_card_waits_for_the_vote_commit() -> None:
    world = _World()
    press = replace(_press(feedback_value(str(RUN_ID), helpful=False)), platform="teams")
    with patch(f"{MODULE}.spawn_after_commit") as defer:
        rated, mocks = await _rate(world, press)

    assert rated
    mocks["create_rating"].assert_awaited_once()
    world.adapter.settle_feedback.assert_not_awaited()
    world.adapter.ask_feedback_comment.assert_not_awaited()
    await defer.call_args.args[1]
    world.adapter.ask_feedback_comment.assert_awaited_once_with(
        "xoxb", press, str(RUN_ID), bot_id=press.bot_id
    )


async def test_a_form_that_would_not_open_leaves_the_rating() -> None:
    world = _World()
    world.adapter.ask_feedback_comment.side_effect = RuntimeError("no trigger")

    rated, _mocks = await _rate(world, _press(feedback_value(str(RUN_ID), helpful=False)))

    assert rated


async def test_what_was_wrong_is_kept_on_the_rating_it_follows() -> None:
    world = _World()
    world.existing = MagicMock(rating=-1, comment=None)

    kept, mocks = await _comment(world, _said())

    assert kept
    assert mocks["update_rating"].await_args.kwargs == {"new_rating": -1, "comment": "Wrong dates"}


async def test_a_comment_with_no_rating_yet_is_a_thumbs_down() -> None:
    world = _World()

    kept, mocks = await _comment(world, _said())

    assert kept
    assert mocks["create_rating"].await_args.kwargs["rating"] == -1
    assert mocks["create_rating"].await_args.kwargs["comment"] == "Wrong dates"


@pytest.mark.security
@pytest.mark.parametrize("downvote_exists", [True, False])
async def test_a_teams_comment_requires_the_same_member_s_current_downvote(
    downvote_exists: bool,
) -> None:
    world = _World()
    with ExitStack() as stack:
        mocks = {p.attribute: stack.enter_context(p) for p in world.patches()}
        mocks["comment_on_downvote"].return_value = downvote_exists
        kept = await ChannelFeedback(MagicMock()).comment(replace(_said(), platform="teams"))

    assert kept is downvote_exists
    assert mocks["comment_on_downvote"].await_args.kwargs == {
        "message_id": world.answer.id,
        "user_id": USER_ID,
        "comment": "Wrong dates",
    }
    mocks["create_rating"].assert_not_awaited()
    mocks["update_rating"].assert_not_awaited()


async def test_a_rating_without_a_comment_keeps_the_one_it_had() -> None:
    world = _World()
    world.existing = MagicMock(rating=-1, comment="Wrong dates")

    _rated, mocks = await _rate(world, _press())
    assert mocks["update_rating"].await_args.kwargs == {"new_rating": 1, "comment": "Wrong dates"}


@pytest.mark.parametrize("change", ["no_bot", "bad_run"])
async def test_a_comment_it_cannot_attribute_is_dropped(change: str) -> None:
    world = _World()
    if change == "no_bot":
        world.bot = None

    kept, mocks = await _comment(world, _said(run="nope" if change == "bad_run" else None))

    assert not kept
    mocks["create_rating"].assert_not_awaited()


async def test_a_comment_is_kept_in_the_background_and_a_failure_only_logged() -> None:
    module = "app.worker.background.channel"
    with (
        patch(f"{module}.get_db_context") as db_context,
        patch(f"{module}.ChannelFeedback") as feedback,
    ):
        db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        db_context.return_value.__aexit__ = AsyncMock(return_value=False)
        feedback.return_value.comment = AsyncMock(return_value=True)
        assert await process_feedback_comment(_said()) is True
        feedback.return_value.comment.side_effect = RuntimeError("boom")
        assert await process_feedback_comment(_said()) is False

    assert feedback.return_value.comment.await_count == 2


@pytest.mark.parametrize("saved", [True, False])
async def test_a_teams_comment_says_on_its_card_whether_it_was_kept(saved: bool) -> None:
    module = "app.worker.background.channel"
    adapter = MagicMock(settle_feedback_comment=AsyncMock())
    with (
        patch(f"{module}.process_feedback_comment", AsyncMock(return_value=saved)),
        patch(f"{module}.teams_adapter", return_value=adapter),
        patch(f"{module}.sender_language", AsyncMock(return_value="fr")),
    ):
        await process_teams_feedback_comment(_said(), "token", "chat", "card-1")

    adapter.settle_feedback_comment.assert_awaited_once_with(
        "token", "chat", "card-1", saved=saved, locale="fr"
    )


async def test_a_teams_card_is_settled_in_english_when_its_writer_cannot_be_looked_up() -> None:
    module = "app.worker.background.channel"
    adapter = MagicMock(settle_feedback_comment=AsyncMock())
    with (
        patch(f"{module}.process_feedback_comment", AsyncMock(return_value=True)),
        patch(f"{module}.teams_adapter", return_value=adapter),
        patch(f"{module}.get_db_context", side_effect=RuntimeError("database down")),
    ):
        await process_teams_feedback_comment(_said(), "token", "chat", "card-1")

    assert adapter.settle_feedback_comment.await_args.kwargs["locale"] == "en"


async def test_a_teams_card_that_cannot_be_settled_is_only_logged() -> None:
    module = "app.worker.background.channel"
    adapter = MagicMock(settle_feedback_comment=AsyncMock(side_effect=RuntimeError("gone")))
    with (
        patch(f"{module}.process_feedback_comment", AsyncMock(return_value=True)),
        patch(f"{module}.teams_adapter", return_value=adapter),
    ):
        await process_teams_feedback_comment(_said(), "token", "chat", None)

    adapter.settle_feedback_comment.assert_awaited_once()


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("nothing", "aos:prompt:0"),
        ("nothing", "aosfb:not-a-uuid:+"),
        ("no_bot", None),
        ("inactive", None),
        ("no_run", None),
        ("unlinked", None),
        ("no_answer", None),
    ],
)
async def test_anything_it_cannot_attribute_is_not_recorded(change: str, value: str | None) -> None:
    world = _World()
    if change == "no_bot":
        world.bot = None
    elif change == "inactive":
        world.bot.is_active = False
    elif change == "no_run":
        world.run = None
    elif change == "unlinked":
        world.ctx = None
    elif change == "no_answer":
        world.answer.role = "user"

    rated, mocks = await _rate(world, _press(value))

    assert not rated
    mocks["create_rating"].assert_not_awaited()


async def test_a_thumbs_press_goes_to_the_rating_and_a_prompt_press_to_the_prompt() -> None:
    module = "app.worker.background.channel"
    with (
        patch(f"{module}.get_db_context") as db_context,
        patch(f"{module}.ChannelFeedback") as feedback,
        patch(f"{module}.ChannelPrompts") as prompts,
    ):
        db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        db_context.return_value.__aexit__ = AsyncMock(return_value=False)
        feedback.return_value.rate = AsyncMock()
        prompts.return_value.press = AsyncMock()

        await process_channel_press(_press())
        await process_channel_press(_press("aos:prompt:1"))

    feedback.return_value.rate.assert_awaited_once()
    prompts.return_value.press.assert_awaited_once()


async def test_an_unlinked_presser_gets_a_refusal_and_can_retry_after_linking() -> None:
    world = _World()
    with ExitStack() as stack:
        mocks = {one.attribute: stack.enter_context(one) for one in world.patches()}
        mocks["linked_member"].return_value = None
        service = ChannelFeedback(MagicMock())
        assert await service.rate_result(_press()) == FeedbackOutcome.LINK_REQUIRED
        mocks["create_rating"].assert_not_awaited()
        world.adapter.settle_feedback.assert_not_awaited()
        mocks["linked_member"].return_value = world.ctx
        assert await service.rate_result(_press()) == FeedbackOutcome.SAVED
        mocks["create_rating"].assert_awaited_once()
        world.adapter.settle_feedback.assert_awaited_once()


async def test_a_verified_mattermost_participant_can_rate_without_an_application_account() -> None:
    world = _World()
    world.ctx = None
    identity_id = uuid.uuid4()
    with (
        patch(
            f"{MODULE}.channel_identity_repo.get_or_create",
            AsyncMock(return_value=MagicMock(id=identity_id)),
        ) as identity,
        patch(f"{MODULE}.rating_repo.upsert_channel_rating", AsyncMock()) as save,
    ):
        rated, mocks = await _rate(world, replace(_press(), platform="mattermost"))
    assert rated
    mocks["linked_member"].assert_not_awaited()
    mocks["create_rating"].assert_not_awaited()
    assert identity.await_args.kwargs == {"platform": "mattermost", "platform_user_id": "U1"}
    assert save.await_args.kwargs == {
        "message_id": world.answer.id,
        "channel_identity_id": identity_id,
        "rating": 1,
        "comment": None,
    }


async def test_a_mattermost_comment_uses_the_same_channel_author_without_requiring_a_link() -> None:
    world = _World()
    world.ctx = None
    identity_id = uuid.uuid4()
    with (
        patch(
            f"{MODULE}.channel_identity_repo.get_or_create",
            AsyncMock(return_value=MagicMock(id=identity_id)),
        ),
        patch(f"{MODULE}.rating_repo.upsert_channel_rating", AsyncMock()) as save,
    ):
        kept, mocks = await _comment(world, replace(_said(), platform="mattermost"))
    assert kept
    mocks["linked_member"].assert_not_awaited()
    assert save.await_args.kwargs["channel_identity_id"] == identity_id
    assert save.await_args.kwargs["rating"] is None
    assert save.await_args.kwargs["comment"] == "Wrong dates"


async def test_a_mattermost_vote_without_a_verified_participant_is_not_saved() -> None:
    world = _World()
    with (
        patch(f"{MODULE}.channel_identity_repo.get_or_create", AsyncMock()) as identity,
        patch(f"{MODULE}.rating_repo.upsert_channel_rating", AsyncMock()) as save,
    ):
        rated, _ = await _rate(world, replace(_press(), platform="mattermost", platform_user_id=""))
    assert not rated
    identity.assert_not_awaited()
    save.assert_not_awaited()
