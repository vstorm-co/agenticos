"""Tests for the compiled-email-template loader.

This module exists because of a failure that was invisible for as long as it
took someone to read the server log. `_DIST_DIR` was a fixed four `.parent`
hops from this package, which resolves to `backend/emails/compiled` - a
directory that has never existed. The templates live at the repository root, and
in the container at `/app/emails`, so *every* email raised
`EmailTemplateError`. Every call site wraps the send in
`except Exception: logger.exception(...)`, so registration still returned 201
and the password-reset endpoint still returned 200. The product sent no mail at
all and reported success for all of it.

Two things are therefore asserted here that the loader cannot assert about
itself: that the directory is found from wherever the package is installed, and
that every template the email service can ask for is actually on disk.
"""

import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.email import templates
from app.services.email.exceptions import EmailTemplateError
from app.services.email.providers.base import EmailMessage, SendResult
from app.services.email.service import EmailKey, EmailService
from app.services.email.templates import render_email


class TestFindingTheCompiledDirectory:
    def test_it_is_found_from_the_real_package_location(self) -> None:
        """The bug in one line: this returned a path that did not exist."""
        assert templates._compiled_dir().is_dir()

    @pytest.mark.parametrize(
        "package_depth",
        [
            # The repository layout: emails/ is a sibling of backend/, and the
            # package sits below that. The depth that used to be hardcoded.
            pytest.param(4, id="repository_root"),
            # The container layout: /app/emails beside the app package, one
            # level shallower. The same hardcoded depth resolved to /emails.
            pytest.param(3, id="container_root"),
        ],
    )
    def test_it_is_found_at_either_layout_depth(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, package_depth: int
    ) -> None:
        """Neither layout may depend on the other's nesting depth.

        A fix that added a `.parent` would pass the repository case and break
        the container, which is how this got shipped in the first place.
        """
        compiled = tmp_path / "emails" / "compiled"
        compiled.mkdir(parents=True)
        module = tmp_path.joinpath(*(f"level{n}" for n in range(package_depth))) / "templates.py"
        monkeypatch.setattr(templates, "_SEARCH_ORIGIN", module)

        assert templates._compiled_dir() == compiled

    def test_a_missing_directory_is_refused_loudly(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The failure that was silent must at least name what it looked for."""
        monkeypatch.setattr(templates, "_SEARCH_ORIGIN", tmp_path / "nowhere" / "templates.py")

        with pytest.raises(EmailTemplateError) as caught:
            templates._compiled_dir()

        assert "emails" in str(caught.value)


class TestEveryTemplateTheServiceCanAskFor:
    @pytest.mark.parametrize("key", list(EmailKey), ids=lambda key: key.value)
    def test_both_parts_are_on_disk(self, key: EmailKey) -> None:
        """An email service key with no template is an email that cannot send.

        Parametrized over the enum rather than a hand-written list so adding a
        key without compiling its template fails here instead of in production,
        where the exception is swallowed by the caller.
        """
        compiled = templates._compiled_dir()

        assert (compiled / f"{key.value}.html").is_file()
        assert (compiled / f"{key.value}.txt").is_file()

    @pytest.mark.parametrize("key", list(EmailKey), ids=lambda key: key.value)
    def test_it_renders_without_a_template_error(self, key: EmailKey) -> None:
        subject, html, text = render_email(key.value, {"app_name": "agenticos"})

        assert subject
        assert html
        assert text

    def test_a_key_with_no_template_is_refused(self) -> None:
        with pytest.raises(EmailTemplateError) as caught:
            render_email("no_such_email", {})

        assert "no_such_email.html" in str(caught.value)


class TestRendering:
    def test_the_subject_comes_off_the_first_text_line(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        compiled = _fake_template(
            tmp_path,
            monkeypatch,
            key="greeting",
            html="<p>Hello [[name]]</p>",
            text="Subject: Hello [[name]]\n\nHello [[name]], welcome.",
        )
        assert compiled.is_dir()

        subject, html, text = render_email("greeting", {"name": "Ada"})

        assert subject == "Hello Ada"
        assert html == "<p>Hello Ada</p>"
        assert text == "Hello Ada, welcome."

    def test_a_text_part_without_a_subject_line_loses_its_first_line(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A wart, pinned rather than fixed: the first line is always consumed.

        `render_email` drops line one whether or not it was a `Subject:` header,
        so a text part missing the header falls back to the key for a subject
        *and* silently ships a body with its opening line removed. Every
        template in `emails/compiled/` carries the header, so nothing sent today
        hits this. It is asserted so that authoring a template without the
        header fails here rather than quietly truncating a live email - and so
        that tightening the parser is a deliberate change to this test.
        """
        _fake_template(tmp_path, monkeypatch, key="greeting", html="<p>hi</p>", text="Hello there.")

        subject, _, text = render_email("greeting", {})

        assert subject == "greeting"
        assert text == ""

    def test_an_empty_text_part_still_renders(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_template(tmp_path, monkeypatch, key="greeting", html="<p>hi</p>", text="")

        subject, html, text = render_email("greeting", {})

        assert subject == "greeting"
        assert html == "<p>hi</p>"
        assert text == ""

    def test_a_context_value_cannot_inject_markup_into_the_html_body(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A context value is routinely builder-controlled text (an agent's
        name, a tool id) reaching this from a stored notification's
        `render_context`, not something this module already trusts - it must
        not be spliced into the html body as markup. The text part, never
        interpreted as markup by anything that reads it, keeps the raw value."""
        _fake_template(
            tmp_path,
            monkeypatch,
            key="greeting",
            html="<p>[[agent_name]] says hi</p>",
            text="Subject: [[agent_name]]\n\n[[agent_name]] says hi",
        )

        subject, html, text = render_email(
            "greeting", {"agent_name": "<img src=x onerror=alert(1)>"}
        )

        assert "<img" not in html
        assert html == "<p>&lt;img src=x onerror=alert(1)&gt; says hi</p>"
        assert text == "<img src=x onerror=alert(1)> says hi"
        assert subject == "<img src=x onerror=alert(1)>"

    def test_a_none_value_renders_as_nothing_rather_than_the_word_none(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`unsubscribe_url` defaults to empty; "None" in a live email is worse."""
        _fake_template(
            tmp_path,
            monkeypatch,
            key="greeting",
            html="<a href='[[unsubscribe_url]]'>x</a>",
            text="Subject: hi\n[[unsubscribe_url]]",
        )

        _, html, text = render_email("greeting", {"unsubscribe_url": None})

        assert html == "<a href=''>x</a>"
        assert text == ""

    def test_a_value_with_html_metacharacters_is_escaped_in_the_html_part(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every value substituted here is plain text by contract - an agent's
        own name, chosen by whoever created it, being one - never markup this
        template means to embed. Unescaped, a name like this one breaks out
        of the paragraph it was meant to sit inside as text."""
        _fake_template(
            tmp_path,
            monkeypatch,
            key="greeting",
            html="<p>[[name]]</p>",
            text="Subject: hi\n[[name]]",
        )

        subject, html, text = render_email("greeting", {"name": "<img src=x onerror=alert(1)>&\"'"})

        assert html == "<p>&lt;img src=x onerror=alert(1)&gt;&amp;&quot;&#x27;</p>"
        # The subject and text parts carry no markup to break out of, so the
        # value they ship is the one that was given - unescaped.
        assert subject == "hi"
        assert text == "<img src=x onerror=alert(1)>&\"'"

    def test_an_unsupplied_placeholder_is_left_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Documents the current behaviour: substitution is driven by the context.

        A template referring to a variable nobody passed ships the raw
        `[[placeholder]]` to the recipient. Worth knowing when adding a
        template, and worth failing this test if that is ever tightened.
        """
        _fake_template(
            tmp_path, monkeypatch, key="greeting", html="<p>[[missing]]</p>", text="Subject: hi"
        )

        _, html, _ = render_email("greeting", {})

        assert html == "<p>[[missing]]</p>"


def _fake_template(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    key: str,
    html: str,
    text: str,
) -> Path:
    """Point the loader at a throwaway `emails/compiled/` holding one template."""
    compiled = tmp_path / "emails" / "compiled"
    compiled.mkdir(parents=True, exist_ok=True)
    (compiled / f"{key}.html").write_text(html, encoding="utf-8")
    (compiled / f"{key}.txt").write_text(text, encoding="utf-8")
    monkeypatch.setattr(templates, "_SEARCH_ORIGIN", tmp_path / "pkg" / "templates.py")
    return compiled


class TestApprovalMailNamesWhoAsked:
    """The asker line is in all four approval parts, and costs no blank line when empty (#2656)."""

    @pytest.mark.parametrize("key", [EmailKey.APPROVAL_REQUESTED, EmailKey.APPROVAL_PENDING])
    def test_the_asker_is_named_in_both_parts(self, key: EmailKey) -> None:
        context = {"agent_name": "Bot", "tools": "send_email", "asked_by": "Asked by Eve"}
        _, html, text = render_email(key.value, context)
        assert "Asked by Eve" in html
        assert "Asked by Eve" in text

    @pytest.mark.parametrize("key", [EmailKey.APPROVAL_REQUESTED, EmailKey.APPROVAL_PENDING])
    def test_an_empty_asker_leaves_no_extra_blank_line_in_the_text(self, key: EmailKey) -> None:
        context = {"agent_name": "Bot", "tools": "send_email", "asked_by": ""}
        _, _, text = render_email(key.value, context)
        assert "\n\n\n" not in text


@pytest.mark.security
def test_queued_legacy_budget_mail_keeps_its_explicit_usd_amount() -> None:
    _, html, text = render_email("budget_exceeded", {"spent": "12.50"})
    assert "$12.50" in html and "$12.50" in text
    assert "[[reported_spent]]" not in html
    _, _, unknown = render_email("budget_exceeded", {})
    assert "USD amount unavailable" in unknown
    _, _, modern = render_email(
        "budget_exceeded", {"spent": "12.50", "reported_spent": "PLN 50.00"}
    )
    assert "PLN 50.00" in modern and "$12.50" not in modern


def test_usage_report_mail_retains_its_snapshot_and_old_queued_reports_remain_usd() -> None:
    _, _, old = render_email("usage_report", {"total": "12.50"})
    assert "$12.50" in old and "[[reported_total]]" not in old
    _, html, text = render_email("usage_report", {"total": "12.50", "reported_total": "PLN 50.00"})
    assert "PLN 50.00" in html and "PLN 50.00" in text and "$12.50" not in text


def _placeholders(raw: str) -> set[str]:
    """Every value and section a template part names."""
    return set(re.findall(r"\[\[[#^/]?(\w+)\]\]", raw))


def _compiled(key: EmailKey) -> tuple[str, str]:
    compiled = templates._compiled_dir()
    return (
        (compiled / f"{key.value}.html").read_text(encoding="utf-8"),
        (compiled / f"{key.value}.txt").read_text(encoding="utf-8"),
    )


class TestTheSharedLayout:
    """Every template is one layout: the parts a reader relies on are in all of them."""

    @pytest.mark.parametrize("key", list(EmailKey), ids=lambda key: key.value)
    def test_the_text_part_carries_every_value_the_html_shows(self, key: EmailKey) -> None:
        """A client that shows only the plain part must not lose a link or a fact.

        The exceptions belong to the html part alone: `logo_url` is the header's
        picture, and the text part names the deployment in words instead; `lang`
        is the document's language; `t_paste` is the line under a translated
        button, which the text part does not draw.
        """
        html, text = _compiled(key)

        assert _placeholders(html) - {"logo_url", "lang", "t_paste"} == _placeholders(text)

    @pytest.mark.parametrize("key", list(EmailKey), ids=lambda key: key.value)
    def test_every_button_link_is_also_printed_for_copying(self, key: EmailKey) -> None:
        """A button some clients do not draw still leaves its address readable."""
        html, _ = _compiled(key)

        for name in set(re.findall(r'href="\[\[(\w+)\]\]"', html)):
            assert html.count(f">[[{name}]]</a>") == 1

    @pytest.mark.parametrize(
        "key", [key for key in EmailKey if key is not EmailKey.WORKFLOW_MESSAGE], ids=str
    )
    def test_the_inbox_preview_is_written_not_scraped(self, key: EmailKey) -> None:
        """Without a preheader the inbox previews the wordmark and the heading again.

        The workflow's message is exempt: its body is the workflow's own, and a
        preheader would put words in front of it that its author did not write.
        """
        html, _ = _compiled(key)

        assert "mso-hide:all" in html

    @pytest.mark.parametrize(
        "key", [key for key in EmailKey if key is not EmailKey.WORKFLOW_MESSAGE], ids=str
    )
    def test_the_header_draws_the_deployments_mark_as_a_sized_png(self, key: EmailKey) -> None:
        """A sized image, so a client that blocks it keeps the layout; its alt is empty
        because the name is printed beside it, as on the console's own mark."""
        html, _ = _compiled(key)

        assert '<img src="[[logo_url]]" width="32" height="32" alt=""' in html
        assert ">[[app_name]]</td>" in html

    @pytest.mark.parametrize(
        "key", [key for key in EmailKey if key is not EmailKey.WORKFLOW_MESSAGE], ids=str
    )
    def test_the_footer_links_the_project_in_both_parts(self, key: EmailKey) -> None:
        html, text = _compiled(key)

        assert 'href="https://github.com/vstorm-co/agenticos"' in html
        assert "AgenticOS is open source: https://github.com/vstorm-co/agenticos" in text

    def test_a_workflows_message_carries_no_project_line(self) -> None:
        """It is its author's mail to their own recipient, often a customer."""
        html, text = _compiled(EmailKey.WORKFLOW_MESSAGE)

        assert "github.com" not in html
        assert "github.com" not in text


class TestTheMark:
    def test_it_is_the_deployments_own_touch_icon_at_its_public_origin(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The console draws it - the AgenticOS mark, or a renamed deployment's
        initial on its tile - and serves it without a session, as a PNG."""
        monkeypatch.setattr(templates.settings, "FRONTEND_URL", "https://agents.example.com/")

        _, html, text = render_email(EmailKey.WELCOME.value, {"app_name": "Northwind"})

        assert '<img src="https://agents.example.com/apple-icon"' in html
        assert "apple-icon" not in text

    def test_a_caller_supplied_image_is_kept(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_template(
            tmp_path,
            monkeypatch,
            key="greeting",
            html='<img src="[[logo_url]]">',
            text="Subject: hi",
        )

        _, html, _ = render_email("greeting", {"logo_url": "https://cdn.example/a&b.png"})

        assert html == '<img src="https://cdn.example/a&amp;b.png">'


class TestSections:
    """`[[#name]]` repeats or shows a part, `[[^name]]` stands in when it is absent."""

    def _render(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, html: str, context: dict
    ) -> str:
        _fake_template(tmp_path, monkeypatch, key="greeting", html=html, text="Subject: hi")
        return render_email("greeting", context)[1]

    def test_a_list_repeats_its_section_with_each_items_values(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        html = self._render(
            tmp_path,
            monkeypatch,
            "[[#calls]]<b>[[action]]</b>[[#fields]] [[label]]=[[value]][[/fields]];[[/calls]]",
            {
                "calls": [
                    {"action": "A", "fields": [{"label": "to", "value": "x"}]},
                    {"action": "B"},
                ]
            },
        )

        assert html == "<b>A</b> to=x;<b>B</b>;"

    @pytest.mark.parametrize(
        ("value", "shown"), [("Anna", "by Anna"), ("", ""), (None, ""), ([], "")]
    )
    def test_any_other_value_shows_its_section_once_when_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: object, shown: str
    ) -> None:
        html = self._render(tmp_path, monkeypatch, "[[#who]]by [[who]][[/who]]", {"who": value})

        assert html == shown

    @pytest.mark.parametrize(
        ("context", "shown"), [({}, "none"), ({"calls": []}, "none"), ({"calls": [{}]}, "")]
    )
    def test_an_inverted_section_shows_only_for_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: dict, shown: str
    ) -> None:
        """What a notice stored before a value existed falls back to."""
        html = self._render(tmp_path, monkeypatch, "[[^calls]]none[[/calls]]", context)

        assert html == shown

    def test_a_section_item_that_is_not_a_set_of_values_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(EmailTemplateError) as caught:
            self._render(tmp_path, monkeypatch, "[[#calls]]x[[/calls]]", {"calls": ["send_email"]})

        assert caught.value.details == {"section": "calls"}

    @pytest.mark.security
    def test_a_value_is_never_read_again_as_a_placeholder(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tool argument spelling a placeholder prints its characters, not the link."""
        html = self._render(
            tmp_path,
            monkeypatch,
            "[[#fields]][[value]][[/fields]] [[note]] [[approvals_url]]",
            {
                "fields": [{"value": "[[approvals_url]]"}],
                "note": "[[#fields]][[/fields]]",
                "approvals_url": "https://x",
            },
        )

        assert html == "[[approvals_url]] [[#fields]][[/fields]] https://x"

    @pytest.mark.security
    def test_a_sections_values_are_escaped_in_the_html_part(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        html = self._render(
            tmp_path,
            monkeypatch,
            "[[#fields]]<td>[[value]]</td>[[/fields]]",
            {"fields": [{"value": "<script>alert(1)</script>"}]},
        )

        assert html == "<td>&lt;script&gt;alert(1)&lt;/script&gt;</td>"


def _call(**overrides: object) -> dict[str, object]:
    return {
        "action": "Send email in Gmail",
        "tool": "gmail_send-email",
        "account": "finance@northwind.example",
        "delegate": "",
        "fields": [{"label": "To", "value": "marta@client.example"}],
        "more": "2 more arguments in the console",
        **overrides,
    }


class TestApprovalMailShowsTheCall:
    """What the agent wants to do, in words, with the arguments a decision is made on."""

    def _context(self, **overrides: object) -> dict[str, object]:
        return {
            "agent_name": "Invoice Triage",
            "tools": "gmail_send-email (finance@northwind.example)",
            "wants_to": "send email in Gmail",
            "calls": [_call()],
            "calls_more": "",
            "asked_by": "",
            "on_behalf_of": "Anna Kowalska",
            "approvals_url": "https://agents.example/runs?tab=approvals",
            "app_name": "AgenticOS",
            **overrides,
        }

    def test_a_decider_reads_the_action_its_arguments_and_whose_run_it_is(self) -> None:
        _, html, text = render_email(EmailKey.APPROVAL_REQUESTED.value, self._context())

        for part in (html, text):
            assert "send email in Gmail" in part
            assert "Send email in Gmail" in part
            assert "on behalf of" in part and "Anna Kowalska" in part
            assert "marta@client.example" in part
            assert "2 more arguments in the console" in part
            assert "[[" not in part
        assert (
            "- Send email in Gmail (gmail_send-email)\n  Account: finance@northwind.example" in text
        )
        assert "  To: marta@client.example" in text
        assert ">Review and approve</a>" in html

    def test_the_calls_past_the_first_few_are_counted(self) -> None:
        context = self._context(
            calls=[_call(), _call(action="Create issue in GitHub", account="")],
            calls_more="2 more calls in the console",
            wants_to="make 4 tool calls",
        )

        _, html, text = render_email(EmailKey.APPROVAL_REQUESTED.value, context)

        assert "Create issue in GitHub" in html and "Create issue in GitHub" in text
        assert html.count(">Account</td>") == 1
        assert "\n- 2 more calls in the console" in text
        assert "make 4 tool calls" in text

    def test_a_delegate_asking_is_named(self) -> None:
        _, html, text = render_email(
            EmailKey.APPROVAL_REQUESTED.value, self._context(calls=[_call(delegate="Researcher")])
        )

        assert "Researcher, a delegate" in html
        assert "Asked by: Researcher, a delegate" in text

    def test_an_onlooker_reads_the_action_and_nothing_it_would_be_given(self) -> None:
        context = self._context(calls=[_call(fields=[], more="", delegate="")])
        del context["on_behalf_of"], context["approvals_url"]

        _, html, text = render_email(EmailKey.APPROVAL_PENDING.value, context)

        for part in (html, text):
            assert "Send email in Gmail" in part and "finance@northwind.example" in part
            assert "[[" not in part
        assert 'href="https://agents.example' not in html

    @pytest.mark.parametrize("key", [EmailKey.APPROVAL_REQUESTED, EmailKey.APPROVAL_PENDING])
    def test_the_pending_template_has_no_place_for_arguments(self, key: EmailKey) -> None:
        """Defence in depth beside the send-time strip: the onlooker's template cannot
        print an argument or a person even if one reached it."""
        html, text = _compiled(key)
        names = _placeholders(html) | _placeholders(text)

        if key is EmailKey.APPROVAL_PENDING:
            assert not names & {"fields", "label", "value", "more", "delegate", "on_behalf_of"}
        else:
            assert {"fields", "label", "value", "on_behalf_of"} <= names

    @pytest.mark.parametrize("key", [EmailKey.APPROVAL_REQUESTED, EmailKey.APPROVAL_PENDING])
    def test_a_notice_stored_before_the_calls_falls_back_to_its_tool_list(
        self, key: EmailKey
    ) -> None:
        context = {
            "agent_name": "Bot",
            "tools": "send_email",
            "asked_by": "",
            "approvals_url": "u",
            "app_name": "AgenticOS",
        }

        _, html, text = render_email(key.value, context)

        for part in (html, text):
            assert "parked a tool call" in part
            assert "send_email" in part
            assert "[[" not in part
        assert "Waiting on: send_email" in text


class TestTheInvitationSaysWhatComesNext:
    """Who invited, to what, as which role, until when - and what clicking starts."""

    @pytest.fixture
    def sent(self) -> list[EmailMessage]:
        return []

    async def _invite(
        self, sent: list[EmailMessage], *, expires_at: datetime, custom_role_name: str | None = None
    ) -> EmailMessage:
        provider = MagicMock()
        provider.send = AsyncMock(
            side_effect=lambda message: (
                sent.append(message) or SendResult(provider_message_id="1", accepted=True)
            )
        )
        await EmailService(provider, from_email="team@example.com").send_invitation(
            to="new@acme.test",
            inviter_name="Ada",
            org_name="Acme",
            role="custom" if custom_role_name else "member",
            custom_role_name=custom_role_name,
            expires_at=expires_at,
            accept_url="https://console.example/invitations/tok",
            app_name="AgenticOS",
        )
        return sent[0]

    @pytest.mark.anyio
    async def test_a_custom_role_keeps_its_spelling_in_both_parts(
        self, sent: list[EmailMessage]
    ) -> None:
        message = await self._invite(sent, expires_at=datetime.now(UTC), custom_role_name="QA Lead")
        for part in (message.html, message.text):
            assert "QA Lead" in part

    @pytest.mark.anyio
    async def test_both_parts_name_the_role_the_expiry_and_the_next_step(
        self, sent: list[EmailMessage]
    ) -> None:
        message = await self._invite(sent, expires_at=datetime(2026, 12, 10, 14, 5, tzinfo=UTC))

        for part in (message.html, message.text):
            assert "Member" in part
            assert "December 10, 2026, 14:05 UTC" in part
            assert "create an account with this email address" in part
            assert "[[" not in part

    @pytest.mark.anyio
    async def test_the_expiry_is_told_in_utc_whatever_zone_it_was_stored_in(
        self, sent: list[EmailMessage]
    ) -> None:
        warsaw = timezone(timedelta(hours=1))
        message = await self._invite(sent, expires_at=datetime(2026, 12, 11, 0, 30, tzinfo=warsaw))

        assert "December 10, 2026, 23:30 UTC" in message.text
