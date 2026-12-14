"""The morning briefing of what a person's watches found (#2301).

What is asserted is what the person receives: one notification and one direct
message listing what is new, in their language, never the same finding twice,
and nothing at all for somebody who left or has nothing waiting.
"""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.repositories.agent_run import Overnight
from app.services.proactive import _briefing
from app.services.proactive._briefing import LISTED, Day, _day, _message, brief
from app.services.proactive.facade import ProactiveService
from app.worker.tasks import proactive_tasks

pytestmark = pytest.mark.anyio

BRIEFING = "app.services.proactive._briefing"
ORG = uuid.uuid4()
USER = uuid.uuid4()
NOW = datetime(2026, 10, 23, 6, 0, tzinfo=UTC)


class TestTheMessage:
    def test_it_lists_what_is_new_and_where_the_rest_is(self):
        text = _message("pl", ["Review #12", "ENG-412"], "https://os.example/inbox")
        assert text.splitlines() == [
            "Znaleziska z twoich obserwacji (2):",
            "• Review #12",
            "• ENG-412",
            "Wszystko w twoim inboksie: https://os.example/inbox",
        ]

    def test_a_long_list_is_cut_and_says_how_many_more(self):
        titles = [f"Item {n}" for n in range(LISTED + 2)]
        text = _message("de", titles, "u")
        assert text.count("•") == LISTED
        assert "…und 2 weitere." in text

    def test_portuguese_uses_the_accounts_language_for_every_line(self):
        titles = [f"Item {n}" for n in range(LISTED + 2)]
        text = _message("pt", titles, "https://os.example/inbox")
        assert text.startswith("7 novas descobertas dos seus monitoramentos:")
        assert "…e mais 2." in text
        assert text.endswith("Tudo na sua inbox: https://os.example/inbox")

    def test_a_language_it_was_not_written_in_reads_english(self):
        assert _message("ja", ["x"], "u").startswith("1 new from your watches:")
        assert _message(None, ["x"], "u").startswith("1 new from your watches:")


class TestSendingIt:
    @staticmethod
    def _patches(*, user=True, member=True, findings=None, day=None):
        person = MagicMock(id=USER, is_active=True, locale="en", email="ada@acme.test")
        if user == "inactive":
            person.is_active = False
        return (
            patch(f"{BRIEFING}._day", new=AsyncMock(return_value=day)),
            patch(f"{BRIEFING}.member_repo.mark_briefed", new=AsyncMock()),
            patch(
                f"{BRIEFING}.user_repo.get_by_id",
                new=AsyncMock(return_value=person if user else None),
            ),
            patch(
                f"{BRIEFING}.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock() if member else None),
            ),
            patch(
                f"{BRIEFING}.suggestion_repo.unbriefed_findings",
                new=AsyncMock(return_value=findings or []),
            ),
        )

    async def test_what_waits_is_announced_messaged_and_never_sent_again(self):
        findings = [MagicMock(id=uuid.uuid4(), title=f"Finding {n}") for n in range(2)]
        briefing = AsyncMock()
        direct = AsyncMock(return_value=1)
        mark = AsyncMock()
        with ExitStack() as stack:
            for each in (
                *self._patches(findings=findings),
                patch(f"{BRIEFING}.NotificationService", return_value=MagicMock(briefing=briefing)),
                patch(f"{BRIEFING}.direct_message", new=direct),
                patch(f"{BRIEFING}.suggestion_repo.mark_briefed", new=mark),
            ):
                stack.enter_context(each)
            assert await brief(MagicMock(), ORG, USER, now=NOW) == 2

        assert briefing.await_args.kwargs == {
            "organization_id": ORG,
            "user_id": USER,
            "count": 2,
            "now": NOW,
            "finished": 0,
            "waiting": 0,
            "problems": 0,
            "learned": 0,
        }
        (_db, org, email, text_for) = direct.await_args.args
        assert (org, email) == (ORG, "ada@acme.test")
        assert "• Finding 0" in text_for(MagicMock()) and "/inbox" in text_for(MagicMock())
        assert mark.await_args.kwargs == {
            "suggestion_ids": [finding.id for finding in findings],
            "at": NOW,
        }

    @pytest.mark.parametrize("case", ["no-account", "inactive", "left", "nothing-waiting"])
    async def test_nothing_is_sent_to_whoever_should_not_get_one(self, case):
        direct = AsyncMock()
        with ExitStack() as stack:
            for each in (
                *self._patches(
                    user={"no-account": False, "inactive": "inactive"}.get(case, True),
                    member=case != "left",
                ),
                patch(f"{BRIEFING}.direct_message", new=direct),
            ):
                stack.enter_context(each)
            assert await brief(MagicMock(), ORG, USER, now=NOW) == 0
        direct.assert_not_awaited()

    async def test_the_facade_and_the_worker_hand_it_on(self):
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=MagicMock())
        context.__aexit__ = AsyncMock(return_value=False)
        with (
            patch.object(_briefing, "brief", new=AsyncMock(return_value=3)) as briefed,
            patch.object(proactive_tasks, "get_db_context", return_value=context),
        ):
            assert await ProactiveService(MagicMock()).brief(ORG, USER) == 3
            payload = MagicMock(organization_id=ORG, user_id=USER)
            assert await proactive_tasks.brief_person(payload) == 3
        assert briefed.await_args.args[1:] == (ORG, USER)


def _night(finished=0, failed=0, budget_stopped=0, held_back=0) -> Overnight:
    return Overnight(finished, failed, budget_stopped, held_back)


class TestTheDaysPart:
    """#3959: the night in short, what waits, what was learned - counts only."""

    def test_only_what_happened_is_said_and_memory_points_at_its_undo(self):
        day = Day(
            night=_night(finished=3, budget_stopped=1, held_back=1),
            approvals=2,
            questions=0,
            learned=4,
        )
        text = _message(
            "en", [], "https://os.example/inbox", day, "https://os.example/settings/memory"
        )
        assert text.splitlines() == [
            "Overnight - finished: 3, stopped by a budget: 1, skipped a step that needed you: 1",
            "Waiting for you - approvals: 2",
            "New in your memory: 4. Review or undo: https://os.example/settings/memory",
            "All of it in your inbox: https://os.example/inbox",
        ]

    def test_it_follows_the_findings_in_the_persons_language(self):
        day = Day(night=_night(failed=1), approvals=0, questions=1, learned=0)
        lines = _message("pl", ["ENG-412"], "u", day, "m").splitlines()
        assert lines[:2] == ["Znaleziska z twoich obserwacji (1):", "• ENG-412"]
        assert lines[2:4] == ["W nocy - nieudane: 1", "Czeka na ciebie - pytania: 1"]

    def test_every_language_has_every_label(self):
        for language in _briefing.HEADING:
            assert language in _briefing.LABELS
            assert "{url}" in _briefing.NEEDS_MODEL[language]

    def test_a_missing_model_is_named_with_where_to_choose_one(self):
        day = Day(night=_night(), approvals=0, questions=0, learned=0, needs_model=True)
        text = _message("en", [], "https://os.example/inbox", day, "", "https://os.example/ai")
        assert "no model is chosen yet. Choose one: https://os.example/ai" in text
        assert not day.counted and not day.empty

    def test_it_knows_what_it_has_to_say(self):
        assert Day(night=_night(), approvals=0, questions=0, learned=0).empty
        day = Day(
            night=_night(failed=1, budget_stopped=2, held_back=1),
            approvals=1,
            questions=1,
            learned=0,
        )
        assert (day.problems, day.waiting, day.empty) == (4, 2, False)


class TestWhoIsDueADay:
    @staticmethod
    def _member(briefed_at=None):
        return MagicMock(organization_id=ORG, briefed_at=briefed_at)

    @staticmethod
    def _repos(stack, *, enabled=True, organization=True, model=True):
        org = (
            MagicMock(
                proactive_enabled=enabled,
                proactive_model_profile_id=uuid.uuid4() if model else None,
            )
            if organization
            else None
        )
        stack.enter_context(
            patch(f"{BRIEFING}.organization_repo.get_by_id", new=AsyncMock(return_value=org))
        )
        overnight = AsyncMock(return_value=_night(finished=1))
        stack.enter_context(patch(f"{BRIEFING}.agent_run_repo.overnight", new=overnight))
        stack.enter_context(
            patch(
                f"{BRIEFING}.agent_run_repo.count_pending_approval_runs",
                new=AsyncMock(return_value=2),
            )
        )
        stack.enter_context(
            patch(f"{BRIEFING}.agent_run_repo.count_unanswered_runs", new=AsyncMock(return_value=1))
        )
        learned = AsyncMock(return_value=5)
        stack.enter_context(patch(f"{BRIEFING}.memory_claim_repo.count_learned", new=learned))
        return overnight, learned

    async def test_it_reads_since_the_last_briefing_in_the_persons_own_memory(self):
        last = NOW - timedelta(hours=23)
        with ExitStack() as stack:
            overnight, learned = self._repos(stack)
            day = await _day(
                MagicMock(),
                self._member(last),
                MagicMock(id=USER, proactive_opt_out=False),
                now=NOW,
            )
        assert day == Day(night=_night(finished=1), approvals=2, questions=1, learned=5)
        assert overnight.await_args.kwargs == {
            "organization_id": ORG,
            "user_id": USER,
            "since": last,
        }
        assert learned.await_args.kwargs["scope_key"] == f"person:{USER}"
        assert learned.await_args.kwargs["since"] == last

    @pytest.mark.parametrize(("role", "told"), [("owner", True), ("member", False)])
    async def test_a_missing_model_is_told_to_whoever_may_choose_it(self, role, told):
        member = MagicMock(organization_id=ORG, briefed_at=None, role=role)
        with ExitStack() as stack:
            self._repos(stack, model=False)
            day = await _day(
                MagicMock(), member, MagicMock(id=USER, proactive_opt_out=False), now=NOW
            )
        assert day is not None and day.needs_model is told

    async def test_a_first_briefing_reads_the_last_day(self):
        with ExitStack() as stack:
            overnight, _ = self._repos(stack)
            await _day(
                MagicMock(), self._member(), MagicMock(id=USER, proactive_opt_out=False), now=NOW
            )
        assert overnight.await_args.kwargs["since"] == NOW - timedelta(hours=20)

    @pytest.mark.parametrize("case", ["off", "no-organization", "opted-out", "briefed-today"])
    async def test_nobody_gets_one_who_should_not(self, case):
        with ExitStack() as stack:
            self._repos(stack, enabled=case != "off", organization=case != "no-organization")
            day = await _day(
                MagicMock(),
                self._member(NOW - timedelta(hours=3) if case == "briefed-today" else None),
                MagicMock(id=USER, proactive_opt_out=case == "opted-out"),
                now=NOW,
            )
        assert day is None


class TestSendingTheDay:
    async def test_a_day_with_no_findings_is_sent_and_stamped(self):
        day = Day(night=_night(failed=1), approvals=1, questions=0, learned=2)
        briefing = AsyncMock()
        direct = AsyncMock(return_value=1)
        mark_findings = AsyncMock()
        with ExitStack() as stack:
            patches = self._patches(day=day)
            for each in (
                *patches,
                patch(f"{BRIEFING}.NotificationService", return_value=MagicMock(briefing=briefing)),
                patch(f"{BRIEFING}.direct_message", new=direct),
                patch(f"{BRIEFING}.suggestion_repo.mark_briefed", new=mark_findings),
            ):
                stack.enter_context(each)
            stamped = _briefing.member_repo.mark_briefed
            assert await brief(MagicMock(), ORG, USER, now=NOW) == 4
        stamped.assert_awaited_once()
        assert stamped.await_args.kwargs == {"at": NOW}
        assert briefing.await_args.kwargs == {
            "organization_id": ORG,
            "user_id": USER,
            "count": 0,
            "now": NOW,
            "finished": 0,
            "waiting": 1,
            "problems": 1,
            "learned": 2,
        }
        text = direct.await_args.args[3](MagicMock())
        assert "/settings/memory" in text and "Overnight - failed: 1" in text
        mark_findings.assert_not_awaited()

    async def test_a_day_with_only_a_missing_model_says_that_alone(self):
        day = Day(night=_night(), approvals=0, questions=0, learned=0, needs_model=True)
        notifications = MagicMock(briefing=AsyncMock(), briefing_needs_model=AsyncMock())
        direct = AsyncMock(return_value=1)
        with ExitStack() as stack:
            for each in (
                *self._patches(day=day),
                patch(f"{BRIEFING}.NotificationService", return_value=notifications),
                patch(f"{BRIEFING}.direct_message", new=direct),
            ):
                stack.enter_context(each)
            assert await brief(MagicMock(), ORG, USER, now=NOW) == 0
        notifications.briefing.assert_not_awaited()
        assert notifications.briefing_needs_model.await_args.kwargs == {
            "organization_id": ORG,
            "user_id": USER,
            "now": NOW,
        }
        text = direct.await_args.args[3](MagicMock())
        assert f"/orgs/{ORG}/members?tab=assistant" in text

    async def test_an_empty_day_is_stamped_but_says_nothing(self):
        direct = AsyncMock()
        with ExitStack() as stack:
            for each in (
                *self._patches(day=Day(night=_night(), approvals=0, questions=0, learned=0)),
                patch(f"{BRIEFING}.direct_message", new=direct),
            ):
                stack.enter_context(each)
            stamped = _briefing.member_repo.mark_briefed
            assert await brief(MagicMock(), ORG, USER, now=NOW) == 0
        stamped.assert_awaited_once()
        direct.assert_not_awaited()

    _patches = staticmethod(TestSendingIt._patches)
