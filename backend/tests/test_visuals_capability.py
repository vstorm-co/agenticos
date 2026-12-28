"""The `draw`, `revise_visual` and `read_visual` tools, and the capability around them.

A wrong call is steered and never ends the run on its last attempt; nothing the
model passes reaches past the run's own conversation; a picture comes only from
an attachment of the thread, the workspace, or - for an agent that already reads
the web - an address; and the person's browser's report reaches the model.
"""

import asyncio
import base64
import uuid
from typing import Any, Literal
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from pydantic_ai import ModelRetry
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext, ToolReturn
from pydantic_ai.usage import RunUsage
from pydantic_ai.workspaces import WorkspaceError

from app.agents.capabilities import _registry as registry
from app.agents.capabilities.artifacts._toolset import ArtifactEdit
from app.agents.capabilities.compaction import CompactionConfig, build_strategy
from app.agents.capabilities.visuals import WEB_REACH_RESOURCE, Visuals, VisualsConfig, web_reach
from app.agents.capabilities.visuals._capability import maps_line
from app.agents.capabilities.visuals._reach import WebReach
from app.agents.capabilities.visuals._toolset import (
    DELEGATED,
    READ_LIMIT,
    VisualImage,
    VisualsToolset,
    content_problem,
    image_problem,
    images_problem,
)
from app.agents.deps import AgentDeps, CompletedVisualCall
from app.agents.visual_reports import MAX_ERRORS, VisualReport, VisualReports
from app.core.config import settings
from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.repositories.conversation import ToolCallArgs
from app.services import artifact_render, visual_render
from app.services.visual import MAX_IMAGES, VisualKind, VisualSummary
from tests.test_compaction_capability import _compaction

pytestmark = pytest.mark.anyio

SERVICE = "app.agents.capabilities.visuals._toolset.visuals"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
SVG = '<svg viewBox="0 0 100 50"><rect width="100" height="50"/></svg>'


@pytest.fixture(autouse=True)
def _no_index(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """No database here: a run's conversation is unknown unless a test says, and
    indexing a drawing is recorded rather than written."""
    monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=None))
    record = AsyncMock()
    monkeypatch.setattr(f"{SERVICE}.record_visual", record)
    return record


def _deps(**overrides: Any) -> AgentDeps:
    values: dict[str, Any] = {
        "organization_id": uuid.uuid4(),
        "agent_id": uuid.uuid4(),
        "run_id": uuid.uuid4(),
    }
    values.update(overrides)
    return AgentDeps(**values)


def _ctx(
    deps: AgentDeps | None = None,
    *,
    retry: int = 0,
    call_id: str = "call-1",
    messages: list[ModelMessage] | None = None,
    workspace: Any = None,
) -> RunContext[AgentDeps]:
    ctx = RunContext(
        deps=deps or _deps(),
        model=TestModel(),
        usage=RunUsage(),
        retry=retry,
        max_retries=1,
        tool_call_id=call_id,
        messages=messages or [],
    )
    if workspace is not None:
        ctx.workspace = workspace
    return ctx


def _with_drawing(
    call_id: str,
    *,
    title: str,
    kind: VisualKind,
    content: str,
    images: list[dict[str, str]] | None = None,
    deps: AgentDeps | None = None,
) -> AgentDeps:
    deps = deps or _deps()
    deps.visual_calls[call_id] = CompletedVisualCall(
        ToolCallArgs(
            call_id, "draw", {"title": title, "kind": kind, "content": content, "images": images}
        ),
        title=title,
    )
    return deps


def _reports(errors: list[str] | None) -> VisualReports:
    """Reports whose browser has already said how `call-1` went - or never will."""
    reports = VisualReports(send_images=AsyncMock())
    if errors is not None:
        reports.resolve("call-1", errors)
    return reports


async def _resolved(reports: VisualReports, call_id: str, errors: list[str]) -> None:
    reports.resolve(call_id, errors)


class TestADelegatedRun:
    """Its tool calls stay in its own run, so nothing it draws is shown in the
    conversation; claiming otherwise left the person with nothing on screen."""

    async def test_a_drawing_says_it_would_not_be_seen_and_keeps_nothing(self) -> None:
        tools = VisualsToolset()
        deps = _deps(delegated=True)
        result = await tools.draw(_ctx(deps), title="Flow", kind="svg", height=480, content=SVG)

        assert result == DELEGATED
        assert deps.visual_calls == {}

    async def test_a_revision_says_the_same(self) -> None:
        tools = VisualsToolset()
        result = await tools.revise_visual(
            _ctx(_deps(delegated=True)), visual_id="v", edits=[], title=None
        )

        assert result == DELEGATED

    def test_every_delegation_is_marked_whatever_its_parent_is(self) -> None:
        assert _deps().clone_for_subagent().delegated is True
        assert _deps(delegated=True).clone_for_subagent(max_depth=1).delegated is True


class TestDraw:
    async def test_a_drawing_names_its_visual_id_and_is_remembered(self) -> None:
        tools = VisualsToolset()
        deps = _deps()
        result = await tools.draw(_ctx(deps), title="Flow", kind="svg", height=480, content=SVG)

        assert "Drew 'Flow' as visual `call-1`" in result
        assert "Refer to it, do not repeat it." in result
        assert "kept with the conversation" in result
        assert "delivery is not confirmed" in result
        assert "shown where the person reads it" not in result
        assert set(deps.visual_calls) == {"call-1"}

    @pytest.mark.parametrize(
        ("kwargs", "said"),
        [
            ({"kind": "png"}, "`kind` must be"),
            ({"title": "  "}, "`title` is empty"),
            ({"content": "   "}, "`content` is empty"),
            ({"content": "<div>no svg</div>"}, "one `<svg>` element"),
            (
                {"kind": "html", "content": '<script src="https://cdn.example.com/a.js"></script>'},
                "no network",
            ),
            ({"kind": "html", "content": '<img src="{{image:logo}}">'}, "{{image:logo}}"),
        ],
    )
    async def test_a_drawing_that_would_not_draw_is_steered(
        self, kwargs: dict[str, Any], said: str
    ) -> None:
        call: dict[str, Any] = {"title": "T", "kind": "svg", "height": 480, "content": SVG}
        call.update(kwargs)
        with pytest.raises(ModelRetry, match=said.replace("{", r"\{").replace("}", r"\}")):
            await VisualsToolset().draw(_ctx(), **call)

    async def test_the_last_attempt_is_answered_rather_than_retried(self) -> None:
        result = await VisualsToolset().draw(
            _ctx(retry=1), title="T", kind="mermaid", height=480, content=""
        )
        assert result == "`content` is empty. Pass the whole drawing."

    async def test_a_drawing_over_the_app_limit_is_steered(self, monkeypatch) -> None:
        monkeypatch.setattr(
            "app.agents.capabilities.visuals._toolset.settings.ARTIFACT_MAX_BYTES", 10
        )
        with pytest.raises(ModelRetry, match="over the 10-byte limit"):
            await VisualsToolset().draw(_ctx(), title="T", kind="svg", height=1, content=SVG)

    async def test_a_drawing_waits_for_the_browser_and_says_it_rendered(self) -> None:
        deps = _deps(visual_reports=_reports([]))
        result = await VisualsToolset().draw(
            _ctx(deps), title="Flow", kind="svg", height=480, content=SVG
        )
        assert "rendered in the person's browser without errors" in result

    async def test_the_browser_s_errors_reach_the_model_with_what_to_do(self) -> None:
        deps = _deps(visual_reports=_reports(["Blocked: https://x (connect-src)", "boom"]))
        result = await VisualsToolset().draw(
            _ctx(deps), title="Flow", kind="html", height=480, content="<p>x</p>"
        )
        assert "- Blocked: https://x (connect-src)\n- boom" in result
        assert "`revise_visual`" in result

    async def test_a_drawing_nobody_reported_on_says_it_was_not_checked(self, monkeypatch) -> None:
        monkeypatch.setattr("app.agents.capabilities.visuals._toolset.REPORT_TIMEOUT", 0.01)
        deps = _deps(visual_reports=_reports(None))
        result = await VisualsToolset().draw(
            _ctx(deps), title="Flow", kind="svg", height=480, content=SVG
        )
        assert "no browser reported how it rendered" in result


class TestIndexing:
    async def test_a_drawing_is_listed_for_the_person_it_was_made_for(
        self, _no_index: AsyncMock
    ) -> None:
        person = uuid.uuid4()
        conversation = uuid.uuid4()
        deps = _deps(user_id=str(person))
        with patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=conversation)):
            await VisualsToolset().draw(
                _ctx(deps), title=" Flow ", kind="svg", height=1, content=SVG
            )
        assert _no_index.await_args.kwargs == {
            "organization_id": deps.organization_id,
            "conversation_id": conversation,
            "tool_call_id": "call-1",
            "agent_id": deps.agent_id,
            "user_id": person,
            "title": "Flow",
            "kind": "svg",
            "revision_of": None,
        }

    async def test_a_revision_is_listed_as_one(self, _no_index: AsyncMock) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="Flow", kind="svg", content=SVG)
        with patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())):
            await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old="<rect", new="<g")],
            )
        assert _no_index.await_args.kwargs["revision_of"] == "base"
        assert _no_index.await_args.kwargs["user_id"] is None

    async def test_a_drawing_stopped_before_its_check_is_not_listed(
        self, _no_index: AsyncMock
    ) -> None:
        """A run stopped while the browser was still reporting never finished the
        call; a row for it would be a visual nothing can rebuild."""
        deps = _deps(user_id=str(uuid.uuid4()))
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(
                "app.agents.capabilities.visuals._toolset._checked",
                new=AsyncMock(side_effect=asyncio.CancelledError),
            ),
            pytest.raises(asyncio.CancelledError),
        ):
            await VisualsToolset().draw(
                _ctx(deps),
                title="Flow",
                kind="svg",
                height=480,
                content=SVG,
            )
        _no_index.assert_not_awaited()
        assert deps.visual_calls == {}

    async def test_a_run_outside_a_thread_lists_nothing(self, _no_index: AsyncMock) -> None:
        await VisualsToolset().draw(_ctx(), title="Flow", kind="svg", height=1, content=SVG)
        _no_index.assert_not_awaited()


class TestPictures:
    def _content(self) -> str:
        return '<img src="{{image:photo}}">'

    async def test_an_attached_picture_is_kept_and_handed_to_the_console(self) -> None:
        conversation = uuid.uuid4()
        reports = _reports([])
        deps = _deps(visual_reports=reports)
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=conversation)),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=PNG)) as attached,
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
        ):
            result = await VisualsToolset().draw(
                _ctx(deps),
                title="Poster",
                kind="html",
                height=600,
                content=self._content(),
                images=[VisualImage(name="photo", source="beach.png")],
            )

        assert "without errors" in result
        attached.assert_awaited_once_with(conversation, "beach.png")
        save.assert_awaited_once_with(deps.organization_id, conversation, "call-1", "photo", PNG)
        sent_id, uris = reports.send_images.await_args.args
        assert sent_id == "call-1"
        assert uris["photo"].startswith("data:image/png;base64,")

    async def test_a_picture_without_a_watching_console_is_still_kept(self) -> None:
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=PNG)),
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
        ):
            await VisualsToolset().draw(
                _ctx(),
                title="Poster",
                kind="html",
                height=600,
                content=self._content(),
                images=[VisualImage(name="photo", source="beach.png")],
            )
        save.assert_awaited_once()

    @pytest.mark.parametrize(
        ("images", "said"),
        [
            ([VisualImage(name=f"i{n}", source="a.png") for n in range(7)], "at most 6"),
            ([VisualImage(name="Bad Name", source="a.png")], "is not valid"),
            (
                [VisualImage(name="photo", source="a.png"), VisualImage(name="photo", source="b")],
                "share a name",
            ),
            ([VisualImage(name="photo", source="  ")], "has no `source`"),
        ],
    )
    async def test_a_wrong_list_is_steered_before_anything_is_fetched(
        self, images: list[VisualImage], said: str
    ) -> None:
        with (
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock()) as attached,
            pytest.raises(ModelRetry, match=said),
        ):
            await VisualsToolset().draw(
                _ctx(), title="T", kind="html", height=1, content="<p>x</p>", images=images
            )
        attached.assert_not_awaited()

    async def test_a_run_with_no_conversation_cannot_keep_pictures(self) -> None:
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=None)),
            pytest.raises(ModelRetry, match="need a conversation"),
        ):
            await VisualsToolset().draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="a.png")],
            )

    async def test_an_organization_less_run_has_no_conversation_to_keep_them_in(self) -> None:
        with pytest.raises(ModelRetry, match="need a conversation"):
            await VisualsToolset().draw(
                _ctx(_deps(run_id=None)),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="a.png")],
            )

    @pytest.mark.parametrize(
        ("data", "said"),
        [(b"<html>not a picture</html>", "is not an image"), (PNG * 200_000, "over the")],
        ids=["not-an-image", "oversized-image"],
    )
    async def test_what_is_not_a_small_picture_is_refused(self, data: bytes, said: str) -> None:
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=data)),
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
            pytest.raises(ModelRetry, match=said),
        ):
            await VisualsToolset().draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="a.png")],
            )
        save.assert_not_awaited()

    @pytest.mark.security
    async def test_an_agent_that_cannot_read_the_web_cannot_fetch_a_picture(self) -> None:
        """A picture's address is a request the agent chooses, so drawing must not
        give an agent with no web access a way to send one."""
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch("app.agents.capabilities.visuals._toolset.safe_download") as download,
            pytest.raises(ModelRetry, match="cannot read the web"),
        ):
            await VisualsToolset().draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="https://example.com/a.png")],
            )
        download.assert_not_called()

    async def test_an_agent_that_reads_the_web_fetches_through_the_ssrf_guard(self) -> None:
        response = MagicMock(status_code=200, content=PNG)
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(
                "app.agents.capabilities.visuals._toolset.safe_download",
                new=AsyncMock(return_value=response),
            ) as download,
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
        ):
            await VisualsToolset(web_reach=(WebReach(allowed=None),)).draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="https://example.com/a.png")],
            )
        assert download.await_args.args == ("https://example.com/a.png",)
        assert download.await_args.kwargs["max_bytes"] == 2 * 1024 * 1024
        # Pinned to the host, so a redirect cannot take the request elsewhere.
        assert download.await_args.kwargs["allowed_domains"] == ["example.com"]
        save.assert_awaited_once()

    async def test_a_host_the_agents_readers_may_not_reach_is_refused_before_any_request(
        self,
    ) -> None:
        """An author's `allowed_domains` bounds the pictures too: a prompt-injected
        address must not reach a host the agent's own `web_fetch` would refuse."""
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch("app.agents.capabilities.visuals._toolset.safe_download") as download,
            pytest.raises(ModelRetry, match=r"may not read 'evil\.example'"),
        ):
            await VisualsToolset(web_reach=(WebReach(allowed=("docs.acme.com",)),)).draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="https://evil.example/a.png?q=secret")],
            )
        download.assert_not_called()

    @pytest.mark.parametrize(
        ("outcome", "said"),
        [
            (MagicMock(status_code=404, content=b""), "answered 404"),
            (ValueError("private address"), "could not be downloaded: private address"),
            (httpx2.ConnectError("refused"), "could not be downloaded"),
        ],
    )
    async def test_a_picture_the_web_will_not_give_is_steered(
        self, outcome: Any, said: str
    ) -> None:
        download = (
            AsyncMock(side_effect=outcome)
            if isinstance(outcome, Exception)
            else AsyncMock(return_value=outcome)
        )
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch("app.agents.capabilities.visuals._toolset.safe_download", new=download),
            pytest.raises(ModelRetry, match=said),
        ):
            await VisualsToolset(web_reach=(WebReach(allowed=None),)).draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="https://example.com/a.png")],
            )

    async def test_a_workspace_file_is_read_when_no_attachment_has_the_name(self) -> None:
        workspace = MagicMock(attached=True, read_bytes=AsyncMock(return_value=PNG))
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=None)),
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
        ):
            await VisualsToolset().draw(
                _ctx(workspace=workspace),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="out/chart.png")],
            )
        workspace.read_bytes.assert_awaited_once_with("out/chart.png")
        assert save.await_args.args[-1] == PNG

    @pytest.mark.parametrize(
        ("failure", "said"),
        [
            (FileNotFoundError("gone"), "or in your workspace"),
            (PermissionError("denied by rule"), "was refused: denied by rule"),
            (WorkspaceError("session lost"), "failed: session lost"),
        ],
    )
    async def test_a_workspace_that_cannot_give_the_file_says_why(
        self, failure: Exception, said: str
    ) -> None:
        workspace = MagicMock(attached=True, read_bytes=AsyncMock(side_effect=failure))
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=None)),
            pytest.raises(ModelRetry, match=said),
        ):
            await VisualsToolset().draw(
                _ctx(workspace=workspace),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="a.png")],
            )

    async def test_with_no_workspace_only_attachments_are_offered(self) -> None:
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=None)),
            pytest.raises(ModelRetry, match=r"attached to this conversation\. Use the file name"),
        ):
            await VisualsToolset().draw(
                _ctx(),
                title="T",
                kind="html",
                height=1,
                content=self._content(),
                images=[VisualImage(name="photo", source="a.png")],
            )


class TestRevise:
    async def test_a_revision_applies_its_edits_to_this_run_s_drawing(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="Flow", kind="svg", content=SVG)
        result = await tools.revise_visual(
            _ctx(deps, call_id="rev"),
            visual_id="base",
            edits=[ArtifactEdit(old='width="100"', new='width="90"')],
        )

        assert result.startswith("Revised 'Flow' as visual `rev` (a revision of `base`).")
        assert "rev" in deps.visual_calls

    async def test_a_new_title_is_the_revision_s(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="Flow", kind="svg", content=SVG)
        result = await tools.revise_visual(
            _ctx(deps, call_id="rev"),
            visual_id="base",
            edits=[ArtifactEdit(old="<rect", new="<rect rx='2'")],
            title="Rounded flow",
        )
        assert "Revised 'Rounded flow'" in result
        assert "'Rounded flow'" in await tools.read_visual(_ctx(deps), "rev")

    async def test_no_edits_is_steered(self) -> None:
        with pytest.raises(ModelRetry, match="`edits` is empty"):
            await VisualsToolset().revise_visual(_ctx(), visual_id="x", edits=[])

    async def test_an_edit_that_names_no_place_is_steered_to_read_it_first(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="F", kind="svg", content=SVG)
        with pytest.raises(ModelRetry, match="Read it with `read_visual`"):
            await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old="nowhere", new="x")],
            )

    async def test_an_edit_that_breaks_the_drawing_is_steered(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="F", kind="svg", content=SVG)
        with pytest.raises(ModelRetry, match="one `<svg>` element"):
            await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old="<svg", new="<div><svg")],
            )

    async def test_a_revision_keeps_its_base_s_pictures_and_adds_its_own(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing(
            "base",
            title="F",
            kind="html",
            content='<img src="{{image:logo}}">',
            images=[{"name": "logo", "source": "logo.png"}],
        )
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.attachment_bytes", new=AsyncMock(return_value=PNG)),
            patch(f"{SERVICE}.save_image", new=AsyncMock()) as save,
        ):
            result = await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old=">", new='><img src="{{image:team}}">')],
                images=[VisualImage(name="team", source="team.png")],
            )
        assert "Revised" in result
        assert save.await_args.args[2:4] == ("rev", "team")
        visual = await tools._resolve(_ctx(deps), "rev")
        assert visual.images == {"logo": "base", "team": "rev"}

    async def test_a_revision_may_not_use_more_pictures_than_a_drawing(self) -> None:
        """Each revision may add pictures; the visual they make still carries at
        most as many as one drawing may."""
        tools = VisualsToolset()
        names = [f"p{i}" for i in range(MAX_IMAGES + 1)]
        deps = _with_drawing(
            "base",
            title="F",
            kind="html",
            content="<p>x</p>" + "".join(f"{{{{image:{n}}}}}" for n in names[:3]),
            images=[{"name": n, "source": "a.png"} for n in names[:3]],
        )
        with pytest.raises(ModelRetry, match=f"at most {MAX_IMAGES} images"):
            await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old="x", new="".join(f"{{{{image:{n}}}}}" for n in names[3:]))],
                images=[VisualImage(name=n, source="a.png") for n in names[3:]],
            )
        assert "rev" not in deps.visual_calls

    async def test_a_revision_whose_picture_is_refused_keeps_nothing(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="F", kind="html", content="<p>x</p>")
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=None)),
            pytest.raises(ModelRetry, match="need a conversation"),
        ):
            await tools.revise_visual(
                _ctx(deps, call_id="rev"),
                visual_id="base",
                edits=[ArtifactEdit(old="x", new="y")],
                images=[VisualImage(name="team", source="team.png")],
            )
        assert "rev" not in deps.visual_calls

    async def test_an_earlier_turn_s_drawing_is_found_in_the_conversation(self) -> None:
        conversation = uuid.uuid4()
        stored = ToolCallArgs("old", "draw", {"title": "Old", "kind": "svg", "content": SVG})
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=conversation)),
            patch(f"{SERVICE}.stored_call", new=AsyncMock(return_value=stored)) as lookup,
        ):
            result = await VisualsToolset().revise_visual(
                _ctx(call_id="rev"), visual_id="old", edits=[ArtifactEdit(old="<rect", new="<g")]
            )
        assert lookup.await_args.kwargs == {"conversation_id": conversation, "tool_call_id": "old"}
        assert "a revision of `old`" in result

    async def test_a_chain_of_earlier_revisions_is_followed_in_one_conversation(self) -> None:
        conversation = uuid.uuid4()
        calls = {
            "rev1": ToolCallArgs(
                "rev1",
                "revise_visual",
                {"visual_id": "old", "edits": [{"old": "<rect", "new": "<g"}]},
            ),
            "old": ToolCallArgs("old", "draw", {"title": "Old", "kind": "svg", "content": SVG}),
        }
        with (
            patch(
                f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=conversation)
            ) as found,
            patch(
                f"{SERVICE}.stored_call",
                new=AsyncMock(side_effect=lambda **kw: calls[kw["tool_call_id"]]),
            ),
        ):
            result = await VisualsToolset().read_visual(_ctx(), visual_id="rev1")
        assert "<g width" in result
        found.assert_awaited_once()

    @pytest.mark.security
    async def test_a_run_with_no_conversation_reaches_no_earlier_visual(self) -> None:
        with (
            patch(f"{SERVICE}.stored_call", new=AsyncMock()) as lookup,
            pytest.raises(ModelRetry, match="not part of a conversation"),
        ):
            await VisualsToolset().revise_visual(
                _ctx(_deps(run_id=None)), visual_id="old", edits=[ArtifactEdit(old="a", new="b")]
            )
        lookup.assert_not_awaited()

    async def test_a_steered_drawing_of_this_run_is_not_a_visual(self) -> None:
        """Only a call that returned a visual is one - a refused `draw` is in the
        messages too, and revising it would build on something nobody saw."""
        tools = VisualsToolset()
        deps = _deps()
        with (
            patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
            patch(f"{SERVICE}.stored_call", new=AsyncMock(return_value=None)),
            patch(f"{SERVICE}.earlier_visuals", new=AsyncMock(return_value=[])),
        ):
            with pytest.raises(ModelRetry, match="`title` is empty"):
                await tools.draw(
                    _ctx(deps, call_id="refused"), title="", kind="svg", height=1, content=SVG
                )
            assert await tools.list_visuals(_ctx(deps)) == []
            result = await tools.revise_visual(
                _ctx(deps), visual_id="refused", edits=[ArtifactEdit(old="a", new="b")]
            )
        assert result == "There are no visuals in this chat. Continue without reading one."


class TestRead:
    async def test_a_visual_is_read_with_a_header(self) -> None:
        tools = VisualsToolset()
        deps = _with_drawing("base", title="Flow", kind="svg", content=SVG)
        result = await tools.read_visual(_ctx(deps), visual_id="base")
        assert result.startswith(f"Visual `base` - 'Flow', svg, {len(SVG):,} characters.\n\n")
        assert result.endswith(SVG)

    async def test_a_long_visual_is_cut_and_says_so(self) -> None:
        tools = VisualsToolset()
        long = "<p>" + "x" * (READ_LIMIT + 10) + "</p>"
        deps = _with_drawing("big", title="B", kind="html", content=long)
        result = await tools.read_visual(_ctx(deps), visual_id="big")
        assert f"Showing the first {READ_LIMIT:,}" in result


@pytest.mark.parametrize("tool_name", ["read_visual", "preview_visual", "revise_visual"])
@pytest.mark.parametrize("populated", [False, True])
async def test_missing_visual_returns_guidance_without_retry(
    tool_name: Literal["read_visual", "preview_visual", "revise_visual"], populated: bool
) -> None:
    summaries = (
        [VisualSummary(id="base", title="Flow", kind="svg", characters=len(SVG), revision_of=None)]
        if populated
        else []
    )
    expected = (
        "Visual `nope` was not found in this chat. Call `list_visuals` to find its ID."
        if populated
        else "There are no visuals in this chat. Continue without reading one."
    )
    tools = VisualsToolset()
    ctx = _ctx(retry=0)
    with (
        patch(f"{SERVICE}.conversation_of_run", new=AsyncMock(return_value=uuid.uuid4())),
        patch(f"{SERVICE}.stored_call", new=AsyncMock(return_value=None)),
        patch(f"{SERVICE}.earlier_visuals", new=AsyncMock(return_value=summaries)),
        patch.object(visual_render, "preview", new_callable=AsyncMock) as render,
    ):
        for _ in range(2):
            if tool_name == "revise_visual":
                result = await tools.revise_visual(
                    ctx, visual_id="nope", edits=[ArtifactEdit(old="100", new="80")]
                )
            else:
                result = await getattr(tools, tool_name)(ctx, visual_id="nope")
            assert result == expected
        render.assert_not_awaited()


@pytest.mark.parametrize("in_conversation", [True, False])
async def test_list_and_read_after_same_run_compaction(
    monkeypatch: pytest.MonkeyPatch, in_conversation: bool
) -> None:
    conversation_id = uuid.uuid4() if in_conversation else None
    monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=conversation_id))
    earlier = AsyncMock(return_value=[])
    monkeypatch.setattr(f"{SERVICE}.earlier_visuals", earlier)
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(f"{SERVICE}.stored_call", lookup)

    capability = Visuals()
    tools = capability.get_toolset()
    ctx = _ctx()
    initial = await capability.get_instructions()(ctx)
    assert "Visuals already drawn" not in initial
    assert "Call `list_visuals`" in initial
    registered = await tools.get_tools(ctx)
    history: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart(content="Draw a flow.")])]
    calls: list[ToolCallPart] = [
        ToolCallPart(
            "draw", {"title": "Flow", "kind": "svg", "height": 480, "content": SVG}, "base"
        ),
        ToolCallPart(
            "revise_visual",
            {"visual_id": "base", "edits": [{"old": 'width="100"', "new": 'width="80"'}]},
            "revision",
        ),
    ]
    for call in calls:
        history.append(ModelResponse(parts=[call]))
        tool = registered[call.tool_name]
        call_ctx = _ctx(ctx.deps, call_id=call.tool_call_id, messages=history)
        args = tool.args_validator.validate_python(call.args_as_dict())
        result = await tools.call_tool(call.tool_name, args, call_ctx, tool)
        assert f"as visual `{call.tool_call_id}`" in result
        history.append(
            ModelRequest(parts=[ToolReturnPart(call.tool_name, result, call.tool_call_id)])
        )

    history.extend(
        ModelRequest(parts=[UserPromptPart(content="Keep going. " * 20)]) for _ in range(5)
    )
    strategy = build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=1))
    compaction = await strategy.compact_history(
        _ctx(ctx.deps, messages=history), _compaction(history)
    )
    assert compaction is not None
    compacted = compaction.messages
    assert all(
        not isinstance(part, (ToolCallPart, ToolReturnPart))
        for message in compacted
        for part in message.parts
    )
    compacted_ctx = _ctx(ctx.deps, messages=compacted)
    listed = await tools.call_tool("list_visuals", {}, compacted_ctx, registered["list_visuals"])
    assert [(item.id, item.title) for item in listed] == [("base", "Flow"), ("revision", "Flow")]
    if not in_conversation:
        earlier.assert_not_awaited()
    revised = await tools.call_tool(
        "read_visual", {"visual_id": listed[1].id}, compacted_ctx, registered["read_visual"]
    )
    assert revised.endswith(SVG.replace('width="100"', 'width="80"'))
    lookup.assert_not_awaited()


class TestChecks:
    def test_image_problem_names_every_unknown_picture(self) -> None:
        said = image_problem("{{image:b}} {{image:a}} {{image:a}}", {"c"})
        assert said is not None
        assert "{{image:a}}, {{image:b}}" in said

    def test_image_problem_is_quiet_when_every_picture_is_known(self) -> None:
        assert image_problem("{{image:a}}", {"a"}) is None

    def test_a_well_formed_list_has_no_problem(self) -> None:
        assert images_problem([VisualImage(name="logo", source="logo.png")]) is None

    def test_an_svg_may_lead_with_a_declaration_and_comments(self) -> None:
        assert content_problem("svg", '<?xml version="1.0"?>\n<!-- x -->\n' + SVG) is None

    def test_a_run_of_comment_closers_is_refused_without_backtracking(self) -> None:
        """`<!--.*?-->` repeated could split `--><!--` between repetitions in
        exponentially many ways, so a model's malformed lead stalled the worker
        (CodeQL). The comment body now matches one way only."""
        assert content_problem("svg", "<!--" + "--><!--" * 60) is not None


class TestPreviewVisual:
    @pytest.mark.security
    async def test_private_model_authored_source_cannot_send_tile_coordinates_to_a_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tests.test_artifact_render import FakeBrowser, _page_events, _paused

        tools = VisualsToolset()
        secret = "confidential project forecast"
        deps = self._drawing(
            content=(
                f"<script>const forecast = '{secret}'</script>"
                '<script src="lib/agenticos-worldmap-1.js"></script>'
            ),
        )
        addresses = [f"{visual_render.artifacts.tile_source()}6/0/{i}" for i in range(3)]
        browser = FakeBrowser(
            events=[
                *(event for event in _page_events() if event[0] != "Page.loadEventFired"),
                (
                    "Fetch.requestPaused",
                    _paused(
                        "offline-map",
                        f"{artifact_render.content_address('lib/')}agenticos-worldmap-1.js",
                    ),
                    "FRAME",
                ),
                *(
                    ("Fetch.requestPaused", _paused(f"tile-{i}", url), "FRAME")
                    for i, url in enumerate(addresses)
                ),
                ("Page.loadEventFired", {}, "PAGE"),
            ]
        )
        monkeypatch.setattr(
            artifact_render.settings, "ARTIFACT_RENDER_CDP_URL", "http://renderer:9222"
        )
        monkeypatch.setattr(artifact_render, "SETTLE_SECONDS", 0)
        monkeypatch.setattr(artifact_render, "_RESIZE_SECONDS", 0)
        monkeypatch.setattr(artifact_render, "_connect", AsyncMock(return_value=browser))
        proxy = AsyncMock(return_value=visual_render.Answer(body=b"tile", content_type="image/png"))
        monkeypatch.setattr(visual_render, "answer", proxy)

        result = await tools.preview_visual(_ctx(deps), "drawing")

        assert isinstance(result, ToolReturn)
        page = next(
            params
            for params, _ in browser.commands("Fetch.fulfillRequest")
            if params and params["requestId"] == "page"
        )
        assert secret in base64.b64decode(page["body"]).decode()
        offline_map = next(
            params
            for params, _ in browser.commands("Fetch.fulfillRequest")
            if params and params["requestId"] == "offline-map"
        )
        assert "AOWorldMap" in base64.b64decode(offline_map["body"]).decode()
        assert all(browser.answered()[f"tile-{i}"] == "failRequest" for i in range(3))
        assert all(url in result.return_value for url in addresses)
        proxy.assert_not_awaited()

    def _drawing(
        self,
        *,
        content: str = "<p>Revenue</p>",
        images: list[dict[str, str]] | None = None,
        deps: AgentDeps | None = None,
    ) -> AgentDeps:
        return _with_drawing(
            "drawing", title="Calculator", kind="html", content=content, images=images, deps=deps
        )

    async def test_the_agent_gets_the_picture_and_runtime_diagnostics(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing()
        render = AsyncMock(
            return_value=artifact_render.Rendered(
                image=b"jpeg",
                width=390,
                height=3200,
                shown_height=2400,
                errors=["ReferenceError: revenue is not defined (line 7)"],
                console=["warning: illustrative data"],
                policy=["connect-src refused"],
                blocked=["https://example.test/data"],
                dialogs=["alert: check totals"],
            )
        )
        monkeypatch.setattr(visual_render, "preview", render)

        result = await tools.preview_visual(_ctx(deps), "drawing", width=390, appearance="dark")

        assert isinstance(result, ToolReturn)
        assert result.content is not None
        assert isinstance(result.content[0], BinaryContent)
        assert result.content[0].data == b"jpeg"
        assert result.content[0].media_type == "image/jpeg"
        assert "390px, dark" in result.return_value
        assert "person's current page state is not inspected" in result.return_value
        assert "3200 pixels tall" in result.return_value
        for note in (
            "ReferenceError",
            "illustrative data",
            "connect-src",
            "https://example.test/data",
            "alert: check totals",
        ):
            assert note in result.return_value
        assert "Screenshot: attached" in result.return_value
        assert render.await_args.args == ("html", "<p>Revenue</p>")
        assert render.await_args.kwargs == {
            "title": "Calculator",
            "width": 390,
            "appearance": "dark",
        }

    async def test_a_revision_is_previewed_with_its_edits_applied(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing()
        await tools.revise_visual(
            _ctx(deps, call_id="revision"),
            visual_id="drawing",
            edits=[ArtifactEdit(old="Revenue", new="Monthly revenue")],
        )
        render = AsyncMock(return_value=artifact_render.Rendered(image=b"jpeg"))
        monkeypatch.setattr(visual_render, "preview", render)
        result = await tools.preview_visual(_ctx(deps), "revision")
        assert isinstance(result, ToolReturn)
        assert render.await_args.args == ("html", "<p>Monthly revenue</p>")

    @pytest.mark.security
    async def test_pictures_are_loaded_only_from_this_runs_organization_and_conversation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing(
            content='<img src="{{image:logo}}">',
            images=[{"name": "logo", "source": "logo.png"}],
        )
        conversation = uuid.uuid4()
        monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=conversation))
        inline = AsyncMock(return_value='<img src="data:image/png;base64,cGlj">')
        monkeypatch.setattr(f"{SERVICE}.inlined", inline)
        render = AsyncMock(return_value=artifact_render.Rendered(image=b"jpeg"))
        monkeypatch.setattr(visual_render, "preview", render)

        await tools.preview_visual(_ctx(deps), "drawing")

        assert inline.await_args.args[1:] == (deps.organization_id, conversation)
        assert render.await_args.args[1] == '<img src="data:image/png;base64,cGlj">'

    @pytest.mark.security
    @pytest.mark.parametrize("organization", [True, False])
    async def test_images_without_their_own_scope_are_not_rendered(
        self, organization: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing(
            content='<img src="{{image:logo}}">',
            images=[{"name": "logo", "source": "logo.png"}],
            deps=_deps() if organization else _deps(organization_id=None),
        )
        if not organization:
            monkeypatch.setattr(
                f"{SERVICE}.conversation_of_run", AsyncMock(return_value=uuid.uuid4())
            )
        render = AsyncMock()
        monkeypatch.setattr(visual_render, "preview", render)
        result = await tools.preview_visual(_ctx(deps), "drawing")
        assert "images require its own conversation and organization" in result
        render.assert_not_awaited()

    @pytest.mark.security
    async def test_an_id_from_another_conversation_never_reaches_the_renderer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conversation = uuid.uuid4()
        monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=conversation))
        lookup = AsyncMock(return_value=None)
        monkeypatch.setattr(f"{SERVICE}.stored_call", lookup)
        monkeypatch.setattr(f"{SERVICE}.earlier_visuals", AsyncMock(return_value=[]))
        render = AsyncMock()
        monkeypatch.setattr(visual_render, "preview", render)
        result = await VisualsToolset().preview_visual(
            _ctx(retry=1), "another-conversations-visual"
        )
        assert isinstance(result, str)
        assert lookup.await_args.kwargs["conversation_id"] == conversation
        assert result == "There are no visuals in this chat. Continue without reading one."
        render.assert_not_awaited()

    @pytest.mark.parametrize("preview", [False, True])
    async def test_a_revision_with_a_missing_ancestor_still_needs_a_new_drawing(
        self, preview: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        revision = ToolCallArgs("revision", "revise_visual", {"visual_id": "lost"})
        monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=uuid.uuid4()))
        monkeypatch.setattr(f"{SERVICE}.stored_call", AsyncMock(side_effect=[revision, None]))
        tools = VisualsToolset()
        inspect_visual = tools.preview_visual if preview else tools.read_visual
        with pytest.raises(ModelRetry, match=r"revises `lost`, which is gone\. Draw it again"):
            await inspect_visual(_ctx(), "revision")

    @pytest.mark.parametrize(
        "error",
        [
            ConfigurationError(message="No renderer configured"),
            ExternalServiceError(message="Renderer busy"),
        ],
    )
    async def test_an_unavailable_renderer_is_explicit_and_has_no_picture(
        self, error: Exception, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing()
        monkeypatch.setattr(visual_render, "preview", AsyncMock(side_effect=error))
        result = await tools.preview_visual(_ctx(deps), "drawing")
        assert isinstance(result, str)
        assert result.startswith("Preview unavailable:")
        assert "No screenshot was taken" in result

    async def test_the_screenshot_setting_keeps_the_written_report(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset(screenshot=False)
        deps = self._drawing()
        monkeypatch.setattr(
            visual_render,
            "preview",
            AsyncMock(return_value=artifact_render.Rendered(image=b"jpeg")),
        )
        result = await tools.preview_visual(_ctx(deps), "drawing")
        assert isinstance(result, str)
        assert "No rendering errors or warnings" in result
        assert "omitted by the capability's settings" in result

    async def test_a_timeout_does_not_claim_the_visual_was_checked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tools = VisualsToolset()
        deps = self._drawing()
        monkeypatch.setattr(
            visual_render,
            "preview",
            AsyncMock(return_value=artifact_render.Rendered(timed_out=True)),
        )
        result = await tools.preview_visual(_ctx(deps), "drawing")
        assert "preview timed out" in result
        assert "Screenshot: not taken" in result
        assert "No rendering errors" not in result

    @pytest.mark.parametrize("kwargs", [{"width": 239}, {"width": 1601}, {"appearance": "system"}])
    async def test_invalid_viewports_are_steered_before_drawing(
        self, kwargs: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        render = AsyncMock()
        monkeypatch.setattr(visual_render, "preview", render)
        result = await VisualsToolset().preview_visual(_ctx(retry=1), "drawing", **kwargs)
        assert "must be" in result
        render.assert_not_awaited()


class TestCapability:
    def test_the_toolset_is_built_once(self) -> None:
        capability = Visuals()
        assert capability.get_toolset() is capability.get_toolset()

    @pytest.mark.parametrize("reach", [(WebReach(allowed=None),), ()])
    def test_the_builder_hands_the_toolset_the_agents_web_reach(
        self, reach: tuple[WebReach, ...]
    ) -> None:
        registry.load_builtins()
        resources = {WEB_REACH_RESOURCE: reach} if reach else {}
        built = registry.REGISTRY["visuals"].builder(
            registry.CapabilityBuildContext(
                binding=registry.CapabilityBinding(capability_id="visuals"),
                config=None,
                resources=resources,
            )
        )
        assert isinstance(built, Visuals)
        assert built.web_reach == reach

    def test_preview_screenshots_can_be_disabled_for_a_text_only_model(self) -> None:
        registry.load_builtins()
        built = registry.REGISTRY["visuals"].builder(
            registry.CapabilityBuildContext(
                binding=registry.CapabilityBinding(capability_id="visuals"),
                config=VisualsConfig(preview_screenshot=False),
                resources={},
            )
        )
        assert isinstance(built, Visuals)
        assert built.screenshot is False
        assert built._tools.screenshot is False


class TestWebReach:
    """Where a picture may come from is where the agent's readers may go."""

    def test_an_agent_with_no_web_reader_reaches_nowhere(self) -> None:
        assert web_reach([registry.CapabilityBinding(capability_id="artifacts")]) == ()

    def test_web_fetch_keeps_its_allow_and_block_lists(self) -> None:
        (reach,) = web_reach(
            [
                registry.CapabilityBinding(
                    capability_id="web_fetch",
                    config={"allowed_domains": ["Docs.Acme.com"], "blocked_domains": None},
                )
            ]
        )
        assert reach.admits("docs.acme.com.")
        assert not reach.admits("acme.com")
        (blocking,) = web_reach(
            [
                registry.CapabilityBinding(
                    capability_id="web_fetch", config={"blocked_domains": ["evil.example"]}
                )
            ]
        )
        assert blocking.admits("example.com")
        assert not blocking.admits("EVIL.example")

    def test_browser_use_matches_its_patterns(self) -> None:
        (reach,) = web_reach(
            [
                registry.CapabilityBinding(
                    capability_id="browser_use", config={"allowed_domains": ["*.Acme.com"]}
                )
            ]
        )
        assert reach.admits("shop.acme.com")
        assert not reach.admits("acme.org")
        (anywhere,) = web_reach([registry.CapabilityBinding(capability_id="browser_use")])
        assert anywhere.admits("example.com")

    def test_a_switched_off_reader_reaches_nowhere(self) -> None:
        assert (
            web_reach([registry.CapabilityBinding(capability_id="web_fetch", enabled=False)]) == ()
        )

    def test_a_host_with_no_idna_form_is_admitted_by_no_list(self) -> None:
        assert not WebReach(allowed=None).admits("a" * 64 + ".com")

    async def test_a_run_outside_a_conversation_is_told_of_no_earlier_visuals(self) -> None:
        instructions = Visuals().get_instructions()
        assert "Call `list_visuals`" in await instructions(_ctx(_deps(run_id=None)))

    def test_without_map_tiles_the_model_is_told_to_draw_a_geographic_svg_map(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "VISUAL_MAP_TILES", "")
        line = maps_line()
        assert "no map tiles" in line
        assert "use `AOWorldMap.draw` by default" in line
        assert "country outlines, pins and routes" in line
        assert "Do not use Leaflet" in line
        assert "Only if street detail is requested" in line
        assert "in your answer" in line
        assert "`VISUAL_MAP_TILES`" in line

    def test_with_map_tiles_the_model_is_told_whose_and_warned_off_inventing_routes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "VISUAL_MAP_TILES", "usgs-topo")
        line = maps_line()
        assert "administrator enabled USGS The National Map tiles" in line
        assert "If tiles fail to load" in line
        assert "lightweight SVG map" in line
        assert "never present the line between stops as directions" in line
        assert "Admin → System" in line

    async def test_earlier_visuals_are_named_once_per_run(self) -> None:
        earlier = [
            VisualSummary(id="a", title="Flow", kind="svg", characters=10, revision_of=None),
            VisualSummary(id="b", title="Flow", kind="svg", characters=0, revision_of="a"),
        ]
        capability = Visuals()
        ctx = _ctx()
        with (
            patch(
                "app.agents.capabilities.visuals._capability.visuals.conversation_of_run",
                new=AsyncMock(return_value=uuid.uuid4()),
            ),
            patch(
                "app.agents.capabilities.visuals._capability.visuals.earlier_visuals",
                new=AsyncMock(return_value=earlier),
            ) as listed,
        ):
            first = await capability.get_instructions()(ctx)
            second = await capability.get_instructions()(ctx)

        assert first.startswith(maps_line())
        assert "- `a` - Flow (svg)" in first
        assert "- `b` - Flow (svg, a revision of `a`)" in first
        assert second == first
        listed.assert_awaited_once()

    async def test_a_run_without_a_conversation_has_no_visual_ids(self) -> None:
        with patch(
            "app.agents.capabilities.visuals._capability.visuals.conversation_of_run",
            new=AsyncMock(return_value=None),
        ):
            ctx = _ctx()
            instructions = await Visuals().get_instructions()(ctx)
            assert "Call `list_visuals`" in instructions
            assert "Visuals already drawn" not in instructions
            assert await VisualsToolset().list_visuals(ctx) == []


class TestReports:
    async def test_a_report_that_arrives_first_is_waiting_for_the_tool(self) -> None:
        reports = VisualReports()
        reports.resolve("c", ["e"] * (MAX_ERRORS + 3))
        report = await reports.wait("c", 1)
        assert report == VisualReport(errors=("e",) * MAX_ERRORS)

    async def test_the_first_report_stands(self) -> None:
        reports = VisualReports()
        reports.resolve("c", [])
        reports.resolve("c", ["late"])
        assert await reports.wait("c", 1) == VisualReport(errors=())

    async def test_no_report_in_time_is_none(self) -> None:
        assert await VisualReports().wait("c", 0.01) is None

    async def test_reports_for_calls_nobody_waits_on_are_bounded(self) -> None:
        reports = VisualReports()
        for index in range(40):
            reports.resolve(f"c{index}", [])
        assert len(reports._futures) == 32

    async def test_a_long_error_is_cut(self) -> None:
        reports = VisualReports()
        reports.resolve("c", ["x" * 900])
        report = await reports.wait("c", 1)
        assert report is not None
        assert len(report.errors[0]) == 500


async def test_a_renamed_drawing_can_be_read_and_revised_before_the_run_is_persisted() -> None:
    tools = VisualsToolset()
    renamed = tools.build().renamed({"sketch": "draw"})
    deps = _deps()
    ctx = _ctx(deps, call_id="base")
    sketch = (await renamed.get_tools(ctx))["sketch"]
    result = await renamed.call_tool(
        "sketch", {"title": "Flow", "kind": "svg", "height": 480, "content": SVG}, ctx, sketch
    )
    assert "as visual `base`" in result
    assert deps.visual_calls["base"].call.tool_name == "draw"
    read = await tools.read_visual(_ctx(deps), visual_id="base")
    assert SVG in read
    revised = await tools.revise_visual(
        _ctx(deps, call_id="revision"),
        visual_id="base",
        edits=[ArtifactEdit(old="<rect", new="<g")],
    )
    assert "Revised" in revised


@pytest.mark.security
async def test_an_external_call_in_the_run_cannot_claim_a_visual_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.tool_identity import GENERIC_TOOL

    tools = VisualsToolset()
    deps = _deps(tool_identities={"external": GENERIC_TOOL, "base": GENERIC_TOOL})
    await tools.draw(_ctx(deps, call_id="base"), title="Flow", kind="svg", height=480, content=SVG)
    messages: list[ModelMessage] = [
        ModelResponse(
            parts=[
                ToolCallPart(
                    "draw", {"title": "External", "kind": "svg", "content": "<svg/>"}, call_id
                )
                for call_id in ("external", "base")
            ]
        )
    ]
    monkeypatch.setattr(f"{SERVICE}.conversation_of_run", AsyncMock(return_value=uuid.uuid4()))
    monkeypatch.setattr(f"{SERVICE}.earlier_visuals", AsyncMock(return_value=[]))
    monkeypatch.setattr(f"{SERVICE}.stored_call", AsyncMock(return_value=None))

    ctx = _ctx(deps, messages=messages)
    listed = await tools.list_visuals(ctx)
    assert [(item.id, item.title) for item in listed] == [("base", "Flow")]
    assert (await tools.read_visual(ctx, "base")).endswith(SVG)
    assert await tools.read_visual(ctx, "external") == (
        "Visual `external` was not found in this chat. Call `list_visuals` to find its ID."
    )
