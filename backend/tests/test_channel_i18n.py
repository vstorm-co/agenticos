"""A channel bot's own words follow the language of whoever it says them to."""

import string
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.browser_events import BrowserEvent
from app.db.models.agent_run import RunStatus
from app.services.channels.base import CHANNEL_COMMANDS, AnswerStep
from app.services.channels.discord_protocol import comment_form
from app.services.channels.formatting import LINK_ACCOUNT_INSTRUCTION
from app.services.channels.i18n import (
    DEFAULT_LOCALE,
    LOCALES,
    PHRASES,
    locale_or_default,
    member_locale,
    phrase,
    sender_locale,
)
from app.services.channels.live_reply import LiveReply, _browse_title, doing
from app.services.channels.router import ChannelMessageRouter, _empty_answer
from app.services.channels.slack_answer import feedback_block
from app.services.channels.slack_app import feedback_comment_view

pytestmark = pytest.mark.anyio

I18N = "app.services.channels.i18n"


def _fields(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


class TestTheCatalog:
    def test_every_phrase_has_its_english(self) -> None:
        assert [key for key, texts in PHRASES.items() if DEFAULT_LOCALE not in texts] == []

    def test_bulgarian_has_every_phrase(self) -> None:
        assert [key for key, texts in PHRASES.items() if "bg" not in texts] == []

    def test_a_translation_is_only_for_a_console_language(self) -> None:
        assert {locale for texts in PHRASES.values() for locale in texts} <= LOCALES

    def test_a_translation_takes_the_placeholders_the_english_takes(self) -> None:
        drifted = [
            (key, locale)
            for key, texts in PHRASES.items()
            for locale, text in texts.items()
            if _fields(text) != _fields(texts[DEFAULT_LOCALE])
        ]
        assert drifted == []

    def test_every_run_status_reads_as_a_phrase(self) -> None:
        """`/status` and `/stop` name a run's state: a new one must not reach a chat as an identifier."""
        assert [status for status in RunStatus if f"run.status.{status.value}" not in PHRASES] == []

    def test_every_command_says_what_it_does(self) -> None:
        assert [
            name for name, _ in CHANNEL_COMMANDS if f"command.{name}.about" not in PHRASES
        ] == []

    def test_the_link_instruction_says_what_the_model_is_told_to_say(self) -> None:
        """The agent explains linking with `LINK_ACCOUNT_INSTRUCTION`; the bot must agree."""
        assert phrase("link.instruction") == LINK_ACCOUNT_INSTRUCTION

    def test_the_command_list_keeps_its_english_wording(self) -> None:
        """Telegram's menu and the Teams package still read `CHANNEL_COMMANDS` itself."""
        assert [
            name for name, what in CHANNEL_COMMANDS if phrase(f"command.{name}.about") != what
        ] == []


class TestWhichLanguage:
    @pytest.mark.parametrize(
        ("stated", "used"),
        [
            ("fr", "fr"),
            ("fr-FR", "fr"),
            ("pt_BR", "pt"),
            ("DE", "de"),
            ("it-IT", "it"),
            ("ro-RO", "ro"),
            ("ja", "en"),
            ("", "en"),
            (None, "en"),
        ],
    )
    def test_a_stated_language_is_read_by_its_language_part(
        self, stated: str | None, used: str
    ) -> None:
        assert locale_or_default(stated) == used

    def test_an_untranslated_phrase_falls_back_to_english(self) -> None:
        assert phrase("feedback.thanks", "vi") == "Thanks for rating this answer."

    def test_a_phrase_is_filled_in_its_language(self) -> None:
        assert phrase("command.start", "fr", bot="Ada").startswith("Bienvenue ! Je suis Ada.")
        assert "Ada" in phrase("command.start", "it", bot="Ada")
        assert "Ada" in phrase("command.start", "ro", bot="Ada")

    def test_an_unknown_phrase_is_a_typo_not_a_gap(self) -> None:
        with pytest.raises(KeyError):
            phrase("feedback.nope", "fr")

    async def test_the_members_console_language_wins_over_the_platforms(self) -> None:
        with patch(f"{I18N}.user_repo.get_by_id", AsyncMock(return_value=MagicMock(locale="fr"))):
            assert await member_locale(MagicMock(), uuid.uuid4(), "de-DE") == "fr"

    async def test_without_a_console_language_the_platforms_is_used(self) -> None:
        with patch(f"{I18N}.user_repo.get_by_id", AsyncMock(return_value=MagicMock(locale=None))):
            assert await member_locale(MagicMock(), uuid.uuid4(), "de-DE") == "de"

    async def test_a_sender_nobody_linked_is_spoken_to_in_english(self) -> None:
        looked_up = AsyncMock()
        with patch(f"{I18N}.user_repo.get_by_id", looked_up):
            assert await member_locale(MagicMock(), None) == "en"
        looked_up.assert_not_awaited()

    async def test_a_pressers_language_is_their_linked_members(self) -> None:
        bot = MagicMock(platform="slack")
        with (
            patch(
                f"{I18N}.channel_identity_repo.get_by_platform_user",
                AsyncMock(return_value=MagicMock(user_id=uuid.uuid4())),
            ),
            patch(f"{I18N}.user_repo.get_by_id", AsyncMock(return_value=MagicMock(locale="fr"))),
        ):
            assert await sender_locale(MagicMock(), bot, "slack", "U1") == "fr"

    async def test_an_unknown_presser_keeps_what_the_platform_reported(self) -> None:
        bot = MagicMock(platform="discord")
        with patch(
            f"{I18N}.channel_identity_repo.get_by_platform_user", AsyncMock(return_value=None)
        ):
            assert await sender_locale(MagicMock(), bot, "discord", "1", "fr") == "fr"
            assert await sender_locale(MagicMock(), bot, "discord", "", "fr") == "fr"


class TestWhatTheBotSays:
    async def test_help_lists_the_commands_in_the_senders_language(self) -> None:
        reply = await ChannelMessageRouter()._handle_command(
            "/help",
            SimpleNamespace(platform_chat_id="C1", chat_type="private", locale="fr"),
            SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4(), name="Ada"),
            MagicMock(),
            SimpleNamespace(id=uuid.uuid4(), user_id=None),
            True,
        )
        assert reply is not None
        assert reply.splitlines()[0] == "Commandes disponibles :"
        assert "/new - Commencer une nouvelle conversation" in reply

    def test_an_empty_answer_is_apologised_for_in_the_senders_language(self) -> None:
        answered = SimpleNamespace(awaiting_approval_run_id=None, status="failed")
        assert _empty_answer(answered, "fr") == phrase("answer.empty", "fr")
        assert _empty_answer(answered) == phrase("answer.empty", "en")


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class TestWhileTheAgentWorks:
    """The message being written speaks the sender's language before the answer does."""

    def test_a_tool_says_what_it_does_in_the_senders_language(self) -> None:
        assert doing("web_search", "fr") == "Je cherche sur le web…"
        assert doing("web_search") == "Searching the web…"

    def test_a_tool_nobody_wrote_a_sentence_for_falls_back_in_the_senders_language(self) -> None:
        assert doing("mcp_github_list_pull_requests", "fr") == phrase("status.working", "fr")

    def test_a_language_without_the_phrase_reads_english(self) -> None:
        untranslated = next(
            (
                locale
                for locale in sorted(LOCALES)
                if locale not in PHRASES["status.tool.web_search"]
            ),
            None,
        )
        if untranslated is None:
            pytest.skip("every console language is translated")
        assert doing("web_search", untranslated) == "Searching the web…"

    async def test_the_message_prepares_the_answer_in_the_senders_language(self) -> None:
        push = AsyncMock()
        reply = LiveReply(push, locale="fr", now=_Clock())
        await reply.step(AnswerStep("one", doing("web_fetch", "fr"), "in_progress"))
        assert push.await_args.args[0] == "Je lis une page web…"
        await reply.step(AnswerStep("one", doing("web_fetch", "fr"), "complete"))
        assert push.await_args.args[0] == "Je prépare la réponse…"

    async def test_elapsed_time_reads_in_the_senders_language(self) -> None:
        push = AsyncMock()
        clock = _Clock()
        reply = LiveReply(push, locale="fr", now=clock)
        await reply.step(AnswerStep("one", doing("web_fetch", "fr"), "in_progress"))
        clock.now = 65
        await reply.pulse()
        assert push.await_args.args[0].endswith(" · 1 min 5 s · 0 étapes terminées")

    def test_a_browse_asks_for_its_person_in_their_language(self) -> None:
        needs = BrowserEvent(kind="browser_needs_person", call_id="c", step=1, detail="Connexion")
        held = BrowserEvent(kind="browser_held", call_id="c", step=1)
        assert _browse_title(needs, "fr") == "Action requise : Connexion"
        assert _browse_title(held, "fr") == "Quelqu'un a la main sur le navigateur"
        assert _browse_title(held) == "Someone has the browser"


class TestThePlatformsLimits:
    """A translation longer than a platform allows makes it refuse the whole form."""

    @pytest.mark.parametrize("locale", sorted(LOCALES))
    def test_the_slack_form_fits_slacks_limits(self, locale: str) -> None:
        view = feedback_comment_view("run", locale)
        assert all(len(view[part]["text"]) <= 24 for part in ("title", "submit", "close"))
        buttons = feedback_block("run", locale)["elements"][0]
        assert all(
            len(buttons[side]["text"]["text"]) <= 75
            for side in ("positive_button", "negative_button")
        )

    @pytest.mark.parametrize("locale", sorted(LOCALES))
    def test_the_discord_form_fits_discords_limits(self, locale: str) -> None:
        form = comment_form("run", locale)["data"]
        assert len(form["title"]) <= 45
        assert len(form["components"][0]["components"][0]["label"]) <= 45
