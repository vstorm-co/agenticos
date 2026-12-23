"""`convert.markdown_to_email`: which images travel inside the message, and which refuse it."""

import base64
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import NotFoundError
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed, NodeResult
from app.workflows.nodes.convert_markdown_to_email import _handler as node

pytestmark = pytest.mark.anyio
PNG = b"\x89PNG\r\n\x1a\nimage"
JPEG = b"\xff\xd8\xffpicture"
TABLE, MEDIA, PICTURE = (uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
TABLE_IMAGE = f"/api/tables/{TABLE}/media/{MEDIA}?organization_id={uuid.uuid4()}"


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    state = SimpleNamespace(
        image=AsyncMock(return_value=SimpleNamespace(data=PNG, mime_type="image/png")),
        picture=AsyncMock(return_value=(JPEG, "image/jpeg")),
    )

    @asynccontextmanager
    async def session():
        yield MagicMock()

    monkeypatch.setattr(node, "get_worker_db_context", session)
    monkeypatch.setattr(node, "VirtualTableService", lambda _db: MagicMock(read_image=state.image))
    monkeypatch.setattr(
        node, "RAGDocumentService", lambda _db: MagicMock(readable_picture=state.picture)
    )
    return state


def _dispatch() -> context.DispatchContext:
    org = uuid.uuid4()
    return context.DispatchContext(
        organization_id=org,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=uuid.uuid4(),
            organization_id=org,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        resumed_agent_run_id=None,
    )


async def _run(markdown: str) -> NodeResult:
    with context.dispatching_as(_dispatch()):
        return await node.handle(None, node.ConvertMarkdownToEmailInput(markdown=markdown))


async def test_table_and_document_images_travel_inline(reads: SimpleNamespace) -> None:
    result = await _run(
        f"Dear Ada,\n\n![chart]({TABLE_IMAGE})\n\n![pump](picture:{PICTURE})\n\n![chart again]({TABLE_IMAGE})\n\n![logo](https://example.test/logo.png)"
    )
    assert isinstance(result, Completed)
    output = result.output
    assert isinstance(output, node.ConvertMarkdownToEmailOutput)
    assert '<img src="cid:image1" alt="chart" />' in output.html
    assert '<img src="cid:image2" alt="pump" />' in output.html
    assert '<img src="cid:image1" alt="chart again" />' in output.html
    assert 'src="https://example.test/logo.png"' in output.html
    assert output.body == {"contentType": "HTML", "content": output.html}
    assert output.attachments == [
        {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": "image1.png",
            "contentType": "image/png",
            "contentBytes": base64.b64encode(PNG).decode(),
            "contentId": "image1",
            "isInline": True,
        },
        {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": "image2.jpg",
            "contentType": "image/jpeg",
            "contentBytes": base64.b64encode(JPEG).decode(),
            "contentId": "image2",
            "isInline": True,
        },
    ]
    reads.image.assert_awaited_once()
    (_, table_id, media_id), _ = reads.image.await_args
    assert (table_id, media_id) == (TABLE, MEDIA)
    reads.picture.assert_awaited_once()


async def test_text_is_rendered_without_raw_html(reads: SimpleNamespace) -> None:
    result = await _run("**Hi** <script>alert(1)</script>\n\n| a |\n|---|\n| b |")
    assert isinstance(result, Completed)
    output = result.output
    assert isinstance(output, node.ConvertMarkdownToEmailOutput)
    assert "<strong>Hi</strong>" in output.html
    assert "<script>" not in output.html
    assert "<table>" in output.html
    assert output.attachments == []


@pytest.mark.security
async def test_an_image_out_of_the_runs_reach_fails_the_step(reads: SimpleNamespace) -> None:
    reads.picture.side_effect = NotFoundError(message="Picture not found")
    result = await _run(f"![pump](picture:{PICTURE})")
    assert isinstance(result, Failed)
    assert result.error.code == "EMAIL_IMAGE_NOT_FOUND"
    assert result.error.details == {"address": f"picture:{PICTURE}"}


async def test_images_too_large_for_one_message_fail_the_step(
    reads: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(node, "MAX_INLINE_BYTES", len(PNG) + len(JPEG) - 1)
    result = await _run(f"![a]({TABLE_IMAGE}) ![b](picture:{PICTURE})")
    assert isinstance(result, Failed)
    assert result.error.code == "EMAIL_IMAGES_TOO_LARGE"


async def test_a_step_without_text_is_not_configured() -> None:
    with context.dispatching_as(_dispatch()):
        result = await node.handle(None, None)
    assert isinstance(result, Failed) and result.error.code == "EMAIL_NOT_CONFIGURED"
