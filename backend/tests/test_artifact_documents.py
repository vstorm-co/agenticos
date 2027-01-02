"""The visual editor exchanges Markdown with Word and the published page."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from io import BytesIO
from threading import Event
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from httpx import AsyncClient

from app.api import deps
from app.core.blocking import run_blocking_settled
from app.core.config import settings
from app.core.exceptions import BadRequestError, RateLimitError
from app.core.permissions import OrgRoleName
from app.db.models.artifact import ArtifactMediaType, ArtifactVersion
from app.main import app
from app.services import artifact, artifact_documents, rate_limit
from app.services.authz.types import Credential, Execution, Principal
from app.services.office_word import WordReader

_PATH = f"{settings.API_V1_STR}/apps/documents"
_VISUAL = '~~~agenticos-visual\n{"kind":"html","title":"Calculator","content":"<button>Sum</button>"}\n~~~'
_REPORT = """# Report

**Bold** and *italic* with `code`\\
next line

- Item

1. Step

> Quote

| Team | Hours |
| --- | ---: |
| A | 30 |

~~~py
print("ok")
~~~
"""


def _render(source: str) -> str:
    version = ArtifactVersion(media_type=ArtifactMediaType.MARKDOWN.value, bindings=[])
    return artifact.render(
        version, source.encode(), title="Demo", nonce="test", live=False
    ).decode()


@pytest.mark.security
def test_the_visual_cannot_escape_into_document_markup() -> None:
    visual = {
        "kind": "html",
        "title": '"><script>bad()</script>',
        "content": "</iframe><script>alert()</script>",
    }
    page = _render(f"~~~agenticos-visual\n{json.dumps(visual)}\n~~~")
    assert '<iframe sandbox="allow-scripts" referrerpolicy="no-referrer"' in page
    assert "<script>bad()" not in page
    assert 'srcdoc="&lt;/iframe&gt;&lt;script&gt;alert()&lt;/script&gt;"' in page
    assert "<button>Sum</button>" not in _render(_VISUAL)
    assert 'class="language-agenticos-visual"' in _render("~~~agenticos-visual\n{}\n~~~")
    assert 'class="language-html"' in _render("~~~html\n<script>bad()</script>\n~~~")


def _identity(role: OrgRoleName) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx


@pytest.mark.anyio
async def test_word_round_trip_has_editable_runs_and_table_cells(client: AsyncClient) -> None:
    _identity(OrgRoleName.VIEWER)
    response = await client.post(f"{_PATH}/export", json={"content": _REPORT + "\n" + _VISUAL})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    doc = Document(BytesIO(response.content))
    assert doc.paragraphs[0].text == "Report"
    assert doc.paragraphs[1].runs[0].bold
    assert any(run.italic for run in doc.paragraphs[1].runs)
    assert doc.tables[0].cell(1, 1).text == "30"
    assert doc.paragraphs[-1].text == "Calculator"
    upload = await client.post(f"{_PATH}/import", files={"file": ("sample.docx", response.content)})
    assert upload.status_code == 200
    content = upload.json()["content"]
    assert content.startswith("# Report")
    assert "**Bold** and *italic*" in content
    assert "- Item" in content and "1. Step" in content and "> Quote" in content
    assert "| A | 30 |" in content and "Calculator" in content
    assert "<button>" not in content


@pytest.mark.anyio
@pytest.mark.security
async def test_missing_app_access_cannot_use_converters(client: AsyncClient) -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal.anonymous(uuid4())
    assert (await client.post(f"{_PATH}/export", json={"content": "A"})).status_code == 403
    assert (
        await client.post(f"{_PATH}/import", files={"file": ("x.docx", b"x")})
    ).status_code == 403


def test_word_character_references_remain_literal_through_publication_and_export() -> None:
    document = Document()
    paragraph = document.add_paragraph("R&D &copy; &amp; &#169; ")
    paragraph.add_run("&")
    paragraph.add_run("lt;")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "&reg;"
    stream = BytesIO()
    document.save(stream)
    markdown = artifact_documents.import_docx(stream.getvalue()).content
    rendered = _render(markdown)
    assert "R&amp;D &amp;copy; &amp;amp; &amp;#169; &amp;lt;" in rendered
    assert "&amp;reg;" in rendered
    exported = Document(BytesIO(artifact_documents.export_docx(markdown)))
    assert exported.paragraphs[0].text == paragraph.text
    assert exported.tables[0].cell(0, 0).text == "&reg;"


@pytest.mark.parametrize(("italic", "bold"), [(True, False), (False, True), (True, True)])
def test_adjacent_word_runs_keep_text_and_emphasis(italic: bool, bold: bool) -> None:
    document = Document()
    paragraph = document.add_paragraph("Before ")
    for text in ("one", "two", " &", "copy; "):
        run = paragraph.add_run(text)
        run.italic = italic
        run.bold = bold
        paragraph.add_run()  # A non-text run must not split an emphasis span.
    paragraph.add_run("after")
    stream = BytesIO()
    document.save(stream)
    markdown = artifact_documents.import_docx(stream.getvalue()).content
    marker = "*" * (int(italic) + 2 * int(bold))
    assert markdown == f"Before {marker}onetwo \\&copy;{marker} after"
    assert "onetwo &amp;copy;" in _render(markdown)
    result = Document(BytesIO(artifact_documents.export_docx(markdown))).paragraphs[0]
    assert result.text == paragraph.text
    emphasized = next(run for run in result.runs if "onetwo" in run.text)
    assert emphasized.italic is italic
    assert emphasized.bold is bold


def test_word_tabs_separate_fields_inside_and_between_runs() -> None:
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("Account\t123")
    paragraph.add_run().add_tab()
    paragraph.add_run("Total").bold = True
    paragraph.add_run("\t456")
    stream = BytesIO()
    document.save(stream)
    assert artifact_documents.import_docx(stream.getvalue()).content == "Account 123 **Total** 456"


def _word(xml: bytes) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buf.getvalue()


@pytest.mark.security
@pytest.mark.parametrize(
    "data",
    [
        b"not a zip",
        _word(b"<!DOCTYPE doc><doc/>"),
        _word(b"<doc/>"),
        _word(
            f'<document xmlns="{artifact_documents._WORD[1:-1]}"><body><tbl/></body></document>'.encode()
        ),
        _word(f'<document xmlns="{artifact_documents._WORD[1:-1]}"><body/></document>'.encode()),
    ],
)
def test_malformed_or_empty_word_files_are_refused(data: bytes) -> None:
    with pytest.raises(BadRequestError):
        artifact_documents.import_docx(data)


@pytest.mark.security
def test_upper_bounds_for_upload_body_generated_markdown_and_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    word = artifact_documents.export_docx("Data")
    with monkeypatch.context() as m:
        m.setattr(artifact_documents, "MAX_UPLOAD", 1)
        with pytest.raises(BadRequestError):
            artifact_documents.import_docx(word)
    with monkeypatch.context() as m:
        m.setattr(artifact_documents, "_MAX_BODY", 5)
        with pytest.raises(BadRequestError):
            artifact_documents.import_docx(word)
    with monkeypatch.context() as m:
        m.setattr(settings, "ARTIFACT_MAX_BYTES", 1)
        with pytest.raises(BadRequestError):
            artifact_documents.import_docx(word)
        with pytest.raises(BadRequestError):
            artifact_documents.export_docx("ż")
    with monkeypatch.context() as m:
        m.setattr(artifact_documents, "_MAX_CELLS", 1)
        with pytest.raises(BadRequestError):
            artifact_documents.export_docx(_REPORT)
    monkeypatch.setattr(artifact_documents, "_MAX_TOKENS", 1)
    with pytest.raises(BadRequestError):
        artifact_documents.export_docx(_REPORT)


@pytest.mark.security
def test_word_text_is_literal_even_when_it_looks_like_a_visual() -> None:
    doc = Document()
    doc.add_heading("Title", level=0)
    doc.add_paragraph()
    doc.add_paragraph(" ")
    doc.add_paragraph(_VISUAL)
    output = BytesIO()
    doc.save(output)
    result = artifact_documents.import_docx(output.getvalue())
    assert result.content.startswith("# Title")
    assert "<iframe " not in _render(result.content)


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["documents", "slides"])
async def test_office_import_refusal_precedes_conversion(client: AsyncClient, kind: str) -> None:
    _identity(OrgRoleName.VIEWER)
    path = f"{settings.API_V1_STR}/apps/{kind}/import"
    decisions = [rate_limit.Decision(True, 0), rate_limit.Decision(False, 37)]
    with (
        patch.object(
            rate_limit, "consume_with_local_floor", new=AsyncMock(side_effect=decisions)
        ) as meter,
        patch(f"app.api.routes.v1.artifact_{kind}.run_blocking", new=AsyncMock()) as convert,
    ):
        response = await client.post(path, files={"file": ("sample", b"invalid")})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "37"
    first, second = meter.await_args_list
    assert first.kwargs["surface"] == second.kwargs["surface"] == "app_office_import"
    assert first.kwargs["caller"].startswith(second.kwargs["caller"] + ":user:")
    convert.assert_not_awaited()


@pytest.mark.anyio
async def test_oversized_and_overcompressed_office_files_never_enter_worker(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _identity(OrgRoleName.VIEWER)
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b" " * (2 * 1024 * 1024))
    with patch("app.api.routes.v1.artifact_documents.run_blocking", new=AsyncMock()) as convert:
        for content in [stream.getvalue(), b"invalid"]:
            response = await client.post(f"{_PATH}/import", files={"file": ("file.docx", content)})
            assert response.status_code == 400
        monkeypatch.setattr(artifact_documents, "MAX_UPLOAD", 1)
        response = await client.post(f"{_PATH}/import", files={"file": ("file.docx", b"xx")})
        assert response.status_code == 400
    convert.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("kind", ["documents", "slides"])
@pytest.mark.parametrize("denied", ["member", "organization"])
async def test_office_export_rate_refusal_precedes_reading_json(
    client: AsyncClient, kind: str, denied: str
) -> None:
    _identity(OrgRoleName.VIEWER)
    path = f"{settings.API_V1_STR}/apps/{kind}/export"
    decisions = [rate_limit.Decision(False, 37)]
    if denied == "organization":
        decisions.insert(0, rate_limit.Decision(True, 0))

    async def unread() -> AsyncIterator[bytes]:
        pytest.fail("A refused export must not buffer the request")
        yield b""

    with (
        patch.object(
            rate_limit, "consume_with_local_floor", new=AsyncMock(side_effect=decisions)
        ) as meter,
        patch(
            f"app.api.routes.v1.artifact_{kind}.run_blocking_settled", new=AsyncMock()
        ) as convert,
    ):
        response = await client.post(
            path, content=unread(), headers={"content-type": "application/json"}
        )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "37"
    calls = meter.await_args_list
    assert len(calls) == len(decisions)
    assert all(c.kwargs["surface"] == "app_office_export" for c in calls)
    assert ":user:" in calls[0].kwargs["caller"]
    assert calls[0].kwargs["limit"].attempts == 6
    if denied == "organization":
        assert calls[0].kwargs["caller"].startswith(calls[1].kwargs["caller"] + ":user:")
        assert calls[1].kwargs["limit"].attempts == 30
    convert.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    ("kind", "model"), [("documents", "DocumentMarkdown"), ("slides", "SlideDeck")]
)
async def test_export_slots_bound_chunked_bodies_before_conversion_and_recover_after_errors(
    client: AsyncClient, kind: str, model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    path = f"{settings.API_V1_STR}/apps/{kind}/export"
    spec = app.openapi()
    content = spec["paths"][path]["post"]["requestBody"]["content"]
    assert content["application/json"]["schema"]["$ref"] == f"#/components/schemas/{model}"
    assert model in spec["components"]["schemas"]
    monkeypatch.setattr(settings, "FILE_IO_MAX_WORKERS", 8)
    monkeypatch.setattr(settings, "ARTIFACT_MAX_BYTES", 10)
    headers = {"content-type": "application/json"}

    async def stalled() -> AsyncIterator[bytes]:
        await asyncio.sleep(0.1)
        yield b"{}"

    async def oversized() -> AsyncIterator[bytes]:
        yield b" " * 1024
        yield b" " * 21
        pytest.fail("Stop reading at the export limit")

    with patch(
        f"app.api.routes.v1.artifact_{kind}.run_blocking_settled", new=AsyncMock()
    ) as convert:
        with rate_limit.office_export_slot(ctx.organization_id):
            busy = await client.post(path, content=b"invalid", headers=headers)
            assert busy.status_code == 429 and busy.headers["retry-after"] == "1"
        with rate_limit.office_export_slot(uuid4()), rate_limit.office_export_slot(uuid4()):
            assert (await client.post(path, json={})).status_code == 429
        assert (await client.post(path, content=oversized(), headers=headers)).status_code == 400
        with monkeypatch.context() as limits:
            limits.setattr(deps, "_OFFICE_BODY_TIMEOUT", 0)
            assert (await client.post(path, content=stalled(), headers=headers)).status_code == 400
        assert (await client.post(path, content=b"invalid", headers=headers)).status_code == 422
        assert (
            await client.post(path, content=b"{}", headers={"content-type": "text/plain"})
        ).status_code == 422
        convert.assert_not_awaited()
    with rate_limit.office_export_slot(ctx.organization_id):
        pass


@pytest.mark.anyio
async def test_office_export_cancellation_holds_capacity_until_the_thread_exits() -> None:
    started = asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()
    org = uuid4()

    def convert() -> bytes:
        loop.call_soon_threadsafe(started.set)
        assert release.wait(10)
        return b"document"

    async def export() -> bytes:
        with rate_limit.office_export_slot(org):
            return await run_blocking_settled(convert)

    pending = asyncio.create_task(export())
    try:
        await asyncio.wait_for(started.wait(), 5)
        for _ in range(2):
            pending.cancel()
            await asyncio.sleep(0)
            assert not pending.done()
            with pytest.raises(RateLimitError), rate_limit.office_export_slot(org):
                pytest.fail("The conversion is still running")
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
    with rate_limit.office_export_slot(org):
        pass


def _exported(content: str) -> Any:
    return Document(BytesIO(artifact_documents.export_docx(content)))


def _lists(document: Any) -> list[tuple[str, str]]:
    """Each paragraph with the number Word draws before it."""
    return [
        (line.partition(" ")[0], line.partition(" ")[2])
        for line in WordReader(document).lines()
        if line
    ]


def test_each_exported_list_counts_from_its_own_start() -> None:
    document = _exported("1. a\n2. b\n\ntext x\n\n1. c\n\ntext y\n\n5. d\n6. e")
    assert _lists(document) == [
        ("1.", "a"),
        ("2.", "b"),
        ("text", "x"),
        ("1.", "c"),
        ("text", "y"),
        ("5.", "d"),
        ("6.", "e"),
    ]


def test_an_exported_item_keeps_its_depth_and_its_second_paragraph() -> None:
    document = _exported(
        "1. a\n\n   more a\n\n   - b\n\n     more b\n\n     1. c\n        - d\n2. e"
    )
    assert [(p.style.name, p.text) for p in document.paragraphs] == [
        ("List Number", "a"),
        ("List Continue", "more a"),
        ("List Bullet 2", "b"),
        ("List Continue 2", "more b"),
        ("List Number 3", "c"),
        ("List Bullet 3", "d"),
        ("List Number", "e"),
    ]
    assert _lists(document)[-1] == ("2.", "e")


def test_an_item_that_begins_with_a_list_still_has_its_number() -> None:
    document = _exported("1. - child\n\n   parent\n2. next")
    assert [(p.style.name, p.text) for p in document.paragraphs] == [
        ("List Bullet 2", "child"),
        ("List Number", "parent"),
        ("List Number", "next"),
    ]
    assert _lists(document)[1:] == [("1.", "parent"), ("2.", "next")]


@pytest.mark.security
def test_only_web_and_mail_links_are_exported() -> None:
    document = _exported(
        "[**a** b](https://example.com/x) [c](https://example.com/x) [d](/apps/1) "
        "[e](//server/share) [f](mailto:a@example.com)"
    )
    paragraph = document.paragraphs[0]
    assert paragraph.text == "a b c d e f"
    assert [(link.text, link.address) for link in paragraph.hyperlinks] == [
        ("a b", "https://example.com/x"),
        ("c", "https://example.com/x"),
        ("f", "mailto:a@example.com"),
    ]
    assert paragraph.hyperlinks[0].runs[0].bold
    assert paragraph.hyperlinks[0].runs[0].font.underline


def test_table_columns_keep_their_alignment_in_word() -> None:
    table = _exported("| a | b | c |\n| --- | :-: | --: |\n| 1 | 2 | 3 |").tables[0]
    for row in table.rows:
        assert [cell.paragraphs[0].alignment for cell in row.cells] == [
            None,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.RIGHT,
        ]


def test_a_character_word_cannot_store_is_left_out() -> None:
    visual = json.dumps({"kind": "html", "title": "Ch\x0cart", "content": "x"})
    document = _exported(f"a&#12;b\n\n~~~agenticos-visual\n{visual}\n~~~")
    assert [paragraph.text for paragraph in document.paragraphs] == ["ab", "Chart"]


@pytest.mark.security
def test_many_lists_are_exported_in_time_that_grows_with_their_number() -> None:
    started = time.process_time()
    document = _exported("\n".join(f"{index}{'.)'[index % 2]} a" for index in range(2000)))
    numbers = [p._p.pPr.numPr.numId.val for p in document.paragraphs]
    assert len(set(numbers)) == len(numbers) == 2000
    assert time.process_time() - started < 30
