"""The Dropbox connector against a fake Dropbox account.

`DropboxAccount` (tests/dropbox_fake.py) answers below the HTTP client, so every
header, host, cursor and retry is the connector's own. Failures are queued per
endpoint, which is how a test decides what Dropbox answers next.
"""

import json
import logging
import re
from pathlib import Path

import httpx
import pytest

from app.core.config import settings
from app.core.exceptions import BadRequestError, ExternalServiceError
from app.core.secret_kinds import ApiKeySecret, DropboxAppSecret
from app.services.rag.connectors import (
    CONNECTOR_REGISTRY,
    ConnectionCheck,
    RemoteFile,
    SourceCredentialRefused,
    WithdrawnFile,
)
from app.services.rag.connectors.dropbox import DropboxConfig, DropboxConnector
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    HOME_NAMESPACE,
    REFRESH_TOKEN,
    TEAM_ROOT_NAMESPACE,
    DropboxAccount,
    conflict,
    expired_access_token,
    invalid_access_token,
    invalid_client,
    invalid_grant,
    missing_scope,
    plain_text_400,
    reset,
    server_error,
    throttled,
)

pytestmark = pytest.mark.anyio

CREDENTIAL = DropboxAppSecret(app_key=APP_KEY, app_secret=APP_SECRET, refresh_token=REFRESH_TOKEN)
CONFIG = {"folders": ["/Handbook"]}


class _Fast(DropboxConnector):
    RETRY_BACKOFF = 0.0


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Retries wait on the clock; here they only record how long they would have."""
    waited: list[float] = []

    async def record(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr("app.services.rag.connectors._http.asyncio.sleep", record)
    return waited


@pytest.fixture
def account() -> DropboxAccount:
    dropbox = DropboxAccount()
    dropbox.add("handbook", "Handbook")
    dropbox.add("guide", "Guide.pdf", parent="handbook", content=b"The guide.")
    dropbox.add("faq", "FAQ.md", parent="handbook", content=b"Questions.")
    dropbox.add("sub", "Policies", parent="handbook")
    dropbox.add("leave", "Leave.docx", parent="sub", content=b"Leave policy.")
    dropbox.add_paper("intro", "Intro.paper", "# Intro\n", parent="handbook")
    dropbox.add("photo", "team.png", parent="handbook", content=b"\x89PNG")
    return dropbox


def _connector(account: DropboxAccount) -> _Fast:
    return _Fast(transport=httpx.MockTransport(account.handler))


async def _names(connector: DropboxConnector, config: dict[str, object] = CONFIG) -> list[str]:
    listing = await connector.list_files(config, CREDENTIAL)
    return sorted(f.name for f in listing.files)


async def _fetch(connector: DropboxConnector, file: RemoteFile, tmp_path: Path) -> bytes:
    path = await connector.download_file(file, tmp_path, config=CONFIG, credential=CREDENTIAL)
    return path.read_bytes()


def _file(account: DropboxAccount, item_id: str, name: str, **kwargs: object) -> RemoteFile:
    return RemoteFile(
        id=f"id:{item_id}", name=name, source_path=f"dropbox://id:{item_id}", **kwargs
    )  # type: ignore[arg-type]


def test_it_is_registered_for_its_own_credential_kind() -> None:
    assert CONNECTOR_REGISTRY["dropbox"] is DropboxConnector
    assert DropboxConnector.SECRET_KIND.value == "dropbox_app"
    assert DropboxConnector.DISPLAY_NAME == "Dropbox"


class TestConfig:
    async def _refusal(self, config: dict[str, object]) -> tuple[str, str | None]:
        refusal = await DropboxConnector().validate_config(config)
        assert refusal is not None
        return refusal.message, refusal.field

    async def test_folders_are_required(self) -> None:
        assert await self._refusal({}) == ("Missing required field: Folders", "folders")

    @pytest.mark.parametrize(
        ("folders", "message"),
        [
            (["  ", ""], "Name at least one folder, e.g. /Handbook."),
            (
                [f"/f{i}" for i in range(21)],
                "A source reads at most 20 folders. Split them over several sources.",
            ),
            (
                ["id:abc"],
                "Name folders by path. Dropbox ids and namespaces (id:, ns:) are not supported here.",
            ),
            (
                ["NS:1"],
                "Name folders by path. Dropbox ids and namespaces (id:, ns:) are not supported here.",
            ),
            (
                ["Handbook"],
                "Each folder is a path starting with /, e.g. /Handbook. This one is not: Handbook",
            ),
            (["/a\x07b"], "A folder path may not contain control characters."),
            (["/" + "a" * 1000], "A folder path may be at most 1000 characters."),
            (["/a//b"], "A folder path may not contain empty, . or .. segments: /a//b"),
            (["/a/../b"], "A folder path may not contain empty, . or .. segments: /a/../b"),
            (["/a/."], "A folder path may not contain empty, . or .. segments: /a/."),
            (["//"], "A folder path may not contain empty, . or .. segments: //"),
            (["/Docs", "/docs/"], "/docs/ is listed twice. Dropbox paths ignore case."),
        ],
    )
    async def test_a_folder_is_refused_with_its_reason(
        self, folders: list[str], message: str
    ) -> None:
        assert await self._refusal({"folders": folders}) == (message, "folders")

    @pytest.mark.parametrize(
        ("field", "patterns", "message"),
        [
            ("include", ["a\x00"], "A pattern may not contain control characters."),
            (
                "exclude",
                ["!x"],
                "A pattern cannot start with ! or #. List what to leave out under Exclude patterns.",
            ),
            (
                "exclude",
                ["#x"],
                "A pattern cannot start with ! or #. List what to leave out under Exclude patterns.",
            ),
            ("exclude", ["a/../b"], "A pattern may not contain .. segments."),
            ("exclude", ["a" * 201], "A pattern may be at most 200 characters."),
            ("exclude", [f"*.{i}" for i in range(101)], "A list may hold at most 100 patterns."),
            ("include", [" ", "/"], "Include at least one pattern, e.g. *.pdf."),
        ],
    )
    async def test_a_pattern_is_refused_with_its_reason(
        self, field: str, patterns: list[str], message: str
    ) -> None:
        assert await self._refusal({"folders": ["/a"], field: patterns}) == (message, field)

    async def test_a_good_config_is_accepted_and_normalised_in_the_parsed_model_only(self) -> None:
        config = {"folders": [" / ", "/Handbook/"], "include": ["/*.PDF/", ""], "exclude": []}

        assert await DropboxConnector().validate_config(config) is None
        parsed = DropboxConfig.model_validate(config)
        assert parsed.folders == ["", "/Handbook"]
        assert parsed.include == ["*.PDF"]
        assert DropboxConfig.model_validate({"folders": ["/a"]}).include == list(
            DropboxConfig.model_fields["include"].default_factory()  # type: ignore[call-arg]
        )

    def test_the_three_lists_are_drawn_one_entry_per_line(self) -> None:
        properties = DropboxConfig.model_json_schema()["properties"]

        assert [
            properties[name].get("x-textarea") for name in ("folders", "include", "exclude")
        ] == [
            True,
            True,
            True,
        ]


class TestCredential:
    async def test_a_source_with_no_credential_is_refused(self, account: DropboxAccount) -> None:
        with pytest.raises(BadRequestError, match="no credential"):
            await _connector(account).list_files(CONFIG, None)

    async def test_a_credential_of_another_kind_is_refused(self, account: DropboxAccount) -> None:
        with pytest.raises(
            BadRequestError,
            match=re.escape(
                "A Dropbox source needs a Dropbox app credential. Add one in the Vault and "
                "choose it for this source."
            ),
        ):
            await _connector(account).list_files(CONFIG, ApiKeySecret(api_key="not-a-dropbox-key"))

    @pytest.mark.security
    async def test_the_refresh_token_goes_to_the_token_url_and_the_access_token_to_the_api_hosts(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        await _fetch(connector, listing.files[0], tmp_path)
        await connector.aclose()

        token_requests = [r for r in account.requests if r.url.path == "/oauth2/token"]
        assert [r.url.host for r in token_requests] == ["api.dropboxapi.com"]
        assert "authorization" not in token_requests[0].headers
        for request in account.requests:
            assert request.url.scheme == "https"
            if request.url.path != "/oauth2/token":
                assert request.url.host in {"api.dropboxapi.com", "content.dropboxapi.com"}
                assert request.headers["authorization"].startswith("Bearer sl.")
                assert REFRESH_TOKEN not in request.content.decode() + str(request.headers)
                assert APP_SECRET not in request.content.decode() + str(request.headers)

    async def test_the_token_is_kept_until_its_margin_and_then_renewed(
        self, account: DropboxAccount
    ) -> None:
        connector = _connector(account)
        await _names(connector)
        await _names(connector)
        assert account.tokens_issued == 1

        account.token_expires_in = 100  # inside the 300 s margin: always stale
        connector = _connector(account)
        await _names(connector)
        await _names(connector)
        # Each listing makes two requests (the folder and its subfolder), each needing a new token.
        assert account.tokens_issued == 1 + 4

    async def test_an_expired_access_token_is_renewed_once_and_the_request_repeated(
        self, account: DropboxAccount
    ) -> None:
        connector = _connector(account)
        await _names(connector)
        account.expire_tokens()

        assert "Guide.pdf" in await _names(connector)
        assert account.tokens_issued == 2

    async def test_a_token_expired_twice_in_a_row_is_a_refusal(
        self, account: DropboxAccount
    ) -> None:
        account.queue("files/list_folder", expired_access_token(), expired_access_token())

        with pytest.raises(SourceCredentialRefused, match=r"\(expired_access_token\)"):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("answer", "text"),
        [
            (
                invalid_access_token(),
                "(invalid_access_token). Authorize the app again from the Vault.",
            ),
            (
                missing_scope("files.metadata.read"),
                "The Dropbox app is missing the files.metadata.read permission.",
            ),
            (missing_scope("Not A Scope!"), "The Dropbox app is missing a permission."),
            (httpx.Response(401, json={"error": {".tag": "no_account"}}), "(no_account)"),
            (httpx.Response(401, text="nope"), "(HTTP 401)"),
        ],
    )
    async def test_a_refused_access_token_is_a_credential_refusal_in_our_words(
        self, account: DropboxAccount, answer: httpx.Response, text: str
    ) -> None:
        account.queue("files/list_folder", answer)

        with pytest.raises(SourceCredentialRefused) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert text in caught.value.message
        assert caught.value.details == {"code": "credential_refused"}
        assert "error_summary" not in caught.value.message

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("answer", "text"),
        [
            (invalid_grant(), "no longer accepts the refresh token"),
            (invalid_client(), "Dropbox refused the app key or the app secret (invalid_client)."),
            (httpx.Response(400, json={"error": "unauthorized_client"}), "(unauthorized_client)"),
            (httpx.Response(400, text="boom"), "(HTTP 400)"),
        ],
    )
    async def test_a_refused_sign_in_is_a_credential_refusal_without_dropbox_prose(
        self, account: DropboxAccount, answer: httpx.Response, text: str
    ) -> None:
        account.queue("oauth2/token", answer)

        with pytest.raises(SourceCredentialRefused) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert text in caught.value.message
        assert "Invalid client_id" not in caught.value.message
        assert "revoked" not in caught.value.message.replace("credential is revoked", "")
        assert REFRESH_TOKEN not in caught.value.message
        assert APP_SECRET not in caught.value.message

    async def test_a_sign_in_that_stays_unavailable_ends_with_our_sentence(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        account.queue("oauth2/token", *[throttled(7) for _ in range(4)])

        with pytest.raises(
            ExternalServiceError,
            match=re.escape(
                "Dropbox stayed unavailable or kept throttling signing in to Dropbox after 4 attempts."
            ),
        ):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert sleeps == [7.0, 7.0, 7.0]


class TestChangeFeed:
    async def test_the_first_run_takes_one_recursive_cursor_per_folder_before_any_listing(
        self, account: DropboxAccount
    ) -> None:
        account.add("policies", "Policies")
        config = {"folders": ["/Handbook", "/Policies"]}

        version = await _connector(account).remote_version(config, CREDENTIAL, None)

        assert version.startswith("dropbox/1 ")
        assert len(version.split(" ")) == 3
        assert account.paths("api.dropboxapi.com") == [
            "oauth2/token",
            "files/list_folder/get_latest_cursor",
            "files/list_folder/get_latest_cursor",
        ]
        bodies = [
            json.loads(r.content)
            for r in account.requests
            if r.url.path.endswith("get_latest_cursor")
        ]
        assert bodies == [
            {"path": "/Handbook", "recursive": True, "include_deleted": True},
            {"path": "/Policies", "recursive": True, "include_deleted": True},
        ]

    async def test_with_subfolders_off_the_cursor_is_not_recursive_and_misses_a_subfolder_change(
        self, account: DropboxAccount
    ) -> None:
        config = {"folders": ["/Handbook"], "include_subfolders": False}
        version = await _connector(account).remote_version(config, CREDENTIAL, None)
        body = json.loads(account.requests[-1].content)
        assert body == {"path": "/Handbook", "recursive": False, "include_deleted": True}

        account.edit("leave", b"Changed in a subfolder.")

        assert await _connector(account).remote_version(config, CREDENTIAL, version) == version

    async def test_quiet_cursors_answer_the_previous_version_back(
        self, account: DropboxAccount
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.requests.clear()

        again = await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

        assert again == version
        assert account.paths("api.dropboxapi.com") == ["oauth2/token", "files/list_folder/continue"]

    @pytest.mark.parametrize(
        "change",
        ["edit", "rename", "delete", "subfolder", "paper"],
    )
    async def test_a_change_in_the_folder_gives_a_fresh_version(
        self, account: DropboxAccount, change: str
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        {
            "edit": lambda: account.edit("faq", b"Edited."),
            "rename": lambda: account.rename("guide", "Guide 2026.pdf"),
            "delete": lambda: account.delete("faq"),
            "subfolder": lambda: account.edit("leave", b"Deeper."),
            "paper": lambda: (account.edit_paper("intro", "new"), account.save_paper("intro")),
        }[change]()

        again = await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

        assert again != version
        assert again.startswith("dropbox/1 ")

    async def test_the_cursor_asks_for_deleted_entries_so_a_deletion_is_seen(
        self, account: DropboxAccount
    ) -> None:
        """Dropbox leaves deletions out of a feed whose cursor was made without
        `include_deleted`, so a deleted file would stay searchable."""
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.delete("faq")
        await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

        cursors = [
            json.loads(request.content)
            for request in account.requests
            if request.url.path.endswith("get_latest_cursor")
        ]
        assert cursors
        assert all(body["include_deleted"] is True for body in cursors)

    async def test_a_paper_edit_is_unseen_until_dropbox_saves_the_file(
        self, account: DropboxAccount
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.edit_paper("intro", "# Intro, edited\n")

        assert await _connector(account).remote_version(CONFIG, CREDENTIAL, version) == version

        account.save_paper("intro")

        assert await _connector(account).remote_version(CONFIG, CREDENTIAL, version) != version

    async def test_has_more_on_a_quiet_page_is_followed(self, account: DropboxAccount) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.queue(
            "files/list_folder/continue",
            httpx.Response(200, json={"entries": [], "cursor": "next-position", "has_more": True}),
            httpx.Response(200, json={"entries": [], "cursor": "last-position", "has_more": False}),
        )

        assert await _connector(account).remote_version(CONFIG, CREDENTIAL, version) == version
        continues = [r for r in account.requests if r.url.path.endswith("/continue")]
        assert json.loads(continues[-1].content) == {"cursor": "next-position"}

    @pytest.mark.parametrize(
        "answer",
        [reset(), plain_text_400(), conflict("path", "not_found")],
        ids=["reset", "plain-text 400", "path not found"],
    )
    async def test_a_cursor_dropbox_will_not_honour_relists_without_a_second_continue(
        self, account: DropboxAccount, answer: httpx.Response
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.requests.clear()
        account.queue("files/list_folder/continue", answer)

        fresh = await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

        assert fresh != version
        assert account.paths("api.dropboxapi.com") == [
            "oauth2/token",
            "files/list_folder/continue",
            "files/list_folder/get_latest_cursor",
        ]

    @pytest.mark.parametrize(
        "previous",
        [
            "abc",
            "dropbox/2 AAAA",
            "dropbox/1",
            "dropbox/1 AAAA BBBB",
            "dropbox/1 not a cursor!",
            "dropbox/1 " + "A" * 8193,
        ],
    )
    async def test_a_stored_version_this_connector_did_not_write_is_never_sent_to_dropbox(
        self, account: DropboxAccount, previous: str
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, previous)

        assert version.startswith("dropbox/1 ")
        assert "files/list_folder/continue" not in account.paths()

    async def test_a_throttled_check_is_retried_and_a_denied_one_is_raised(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.queue("files/list_folder/continue", throttled(2))

        assert await _connector(account).remote_version(CONFIG, CREDENTIAL, version) == version
        assert sleeps == [2.0]

        account.queue(
            "files/list_folder/continue",
            httpx.Response(403, json={"error": {".tag": "no_permission"}}),
        )
        with pytest.raises(
            BadRequestError, match=r"Dropbox denied access to a folder's changes \(no_permission\)."
        ):
            await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

    async def test_another_conflict_on_the_check_is_raised_not_relisted(
        self, account: DropboxAccount
    ) -> None:
        version = await _connector(account).remote_version(CONFIG, CREDENTIAL, None)
        account.queue("files/list_folder/continue", conflict("something_else"))

        with pytest.raises(
            ExternalServiceError, match=r"could not complete the request for a folder.s changes"
        ):
            await _connector(account).remote_version(CONFIG, CREDENTIAL, version)

    @pytest.mark.parametrize(
        ("answer", "message"),
        [
            (
                conflict("path", "not_found"),
                "There is no folder /Handbook in this Dropbox, or the app cannot see it. Type "
                "the path as it appears in Dropbox, with your own folder's name if it shows "
                "one. An app with App folder access sees only its own folder, as /.",
            ),
            (conflict("path", "not_folder"), "/Handbook is a file, not a folder."),
        ],
    )
    async def test_a_missing_configured_folder_is_a_named_refusal(
        self, account: DropboxAccount, answer: httpx.Response, message: str
    ) -> None:
        account.queue("files/list_folder/get_latest_cursor", answer)

        with pytest.raises(BadRequestError) as caught:
            await _connector(account).remote_version(CONFIG, CREDENTIAL, None)

        assert caught.value.message == message

    async def test_the_root_is_named_as_a_slash_and_another_conflict_is_not_a_refusal(
        self, account: DropboxAccount
    ) -> None:
        account.queue("files/list_folder/get_latest_cursor", conflict("path", "not_found"))
        with pytest.raises(BadRequestError, match="There is no folder / in this Dropbox"):
            await _connector(account).remote_version({"folders": ["/"]}, CREDENTIAL, None)

        account.queue("files/list_folder/get_latest_cursor", conflict("path", "malformed_path"))
        with pytest.raises(
            ExternalServiceError, match=r"could not complete the request for a folder.s change feed"
        ):
            await _connector(account).remote_version(CONFIG, CREDENTIAL, None)

    async def test_a_cursor_that_is_not_a_cursor_is_not_stored(
        self, account: DropboxAccount
    ) -> None:
        account.queue(
            "files/list_folder/get_latest_cursor",
            httpx.Response(200, json={"cursor": "has spaces"}),
        )

        with pytest.raises(
            ExternalServiceError, match="a cursor this connector does not recognise"
        ):
            await _connector(account).remote_version(CONFIG, CREDENTIAL, None)


class TestListing:
    async def test_the_default_patterns_select_documents_below_the_folder_with_paper_as_markdown(
        self, account: DropboxAccount
    ) -> None:
        connector = _connector(account)

        listing = await connector.list_files(CONFIG, CREDENTIAL)

        assert listing.complete and listing.problems == []
        assert sorted(f.name for f in listing.files) == [
            "FAQ.md",
            "Guide.pdf",
            "Intro.md",
            "Leave.docx",
        ]
        by_name = {f.name: f for f in listing.files}
        assert by_name["Guide.pdf"].source_path == "dropbox://id:guide"
        assert by_name["Guide.pdf"].size == len(b"The guide.")
        assert by_name["Guide.pdf"].modified_at is not None
        assert by_name["Guide.pdf"].revision == (
            f"content:.pdf:{account.content_hash(account.node('guide'))}"
        )
        assert by_name["Intro.md"].source_path == "dropbox://id:intro"
        assert by_name["Intro.md"].size is None
        assert by_name["Intro.md"].revision == (
            f"export:markdown:{account.content_hash(account.node('intro'))}"
        )

    async def test_folders_are_listed_one_level_at_a_time_by_id_with_the_documented_body(
        self, account: DropboxAccount
    ) -> None:
        await _names(_connector(account))

        bodies = [
            json.loads(r.content) for r in account.requests if r.url.path.endswith("/list_folder")
        ]
        assert bodies == [
            {"path": "/Handbook", "recursive": False, "include_deleted": False, "limit": 2000},
            {"path": "id:sub", "recursive": False, "include_deleted": False, "limit": 2000},
        ]

    async def test_pages_are_followed_one_request_at_a_time(self, account: DropboxAccount) -> None:
        account.page_size = 2

        assert await _names(_connector(account)) == [
            "FAQ.md",
            "Guide.pdf",
            "Intro.md",
            "Leave.docx",
        ]
        assert account.paths("api.dropboxapi.com").count("files/list_folder/continue") >= 2

    async def test_subfolders_off_lists_only_the_folder(self, account: DropboxAccount) -> None:
        config = {"folders": ["/Handbook"], "include_subfolders": False}

        assert await _names(_connector(account), config) == ["FAQ.md", "Guide.pdf", "Intro.md"]

    async def test_overlapping_folders_list_each_file_once(self, account: DropboxAccount) -> None:
        config = {"folders": ["/Handbook", "/Handbook/Policies"]}

        names = await _names(_connector(account), config)

        assert names.count("Leave.docx") == 1

    async def test_the_root_is_listed_as_an_empty_path(self, account: DropboxAccount) -> None:
        assert "Guide.pdf" in await _names(_connector(account), {"folders": ["/"]})
        body = json.loads(
            next(r.content for r in account.requests if r.url.path.endswith("/list_folder"))
        )
        assert body["path"] == ""

    @pytest.mark.parametrize(
        ("include", "exclude", "expected"),
        [
            (["*.pdf"], [], ["Guide.pdf"]),
            (["*.PDF", "*.docx"], [], ["Guide.pdf", "Leave.docx"]),
            (["*.md", "*.docx"], ["Policies"], ["FAQ.md"]),
            (["*.docx"], ["Policies/**"], []),
            (["Policies/**/*.docx"], [], ["Leave.docx"]),
            (["Policies/*.docx"], [], ["Leave.docx"]),
            (["*.pdf"], ["guide.*"], []),
            (["*"], ["*.png", "*.paper"], ["FAQ.md", "Guide.pdf", "Leave.docx"]),
        ],
    )
    async def test_patterns_select_by_name_at_any_depth_or_by_path_and_prune_folders(
        self, account: DropboxAccount, include: list[str], exclude: list[str], expected: list[str]
    ) -> None:
        config = {"folders": ["/Handbook"], "include": include, "exclude": exclude}

        listed = await _names(_connector(account), config)

        assert listed == expected

    async def test_a_pruned_folder_is_never_listed(self, account: DropboxAccount) -> None:
        config = {"folders": ["/Handbook"], "exclude": ["Policies"]}
        await _names(_connector(account), config)

        assert [
            json.loads(r.content)["path"]
            for r in account.requests
            if r.url.path.endswith("/list_folder")
        ] == ["/Handbook"]

    async def test_a_literal_bracket_is_matched_with_a_character_class(
        self, account: DropboxAccount
    ) -> None:
        account.add("odd", "[draft] notes.txt", parent="handbook", content=b"x")

        config = {"folders": ["/Handbook"], "include": ["[[]draft]*"]}

        assert await _names(_connector(account), config) == ["[draft] notes.txt"]

    async def test_a_symlink_a_deleted_entry_and_an_unknown_kind_are_not_listed(
        self, account: DropboxAccount
    ) -> None:
        account.add("link", "Link.pdf", parent="handbook", content=b"x", symlink=True)
        page = {
            "entries": [
                {".tag": "deleted", "name": "Gone.pdf", "path_lower": "/gone.pdf"},
                {".tag": "something_new", "name": "New.pdf", "id": "id:new"},
            ],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=page))

        assert (
            await _names(_connector(account), {"folders": ["/Handbook"], "include": ["*.pdf"]})
            == []
        )

        assert "Link.pdf" not in await _names(
            _connector(account), {"folders": ["/Handbook"], "include": ["*.pdf"]}
        )

    async def test_a_file_without_a_content_hash_has_no_revision(
        self, account: DropboxAccount
    ) -> None:
        page = {
            "entries": [
                {".tag": "file", "name": "a.pdf", "id": "id:a", "size": 3, "is_downloadable": True}
            ],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=page))

        listing = await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert [(f.name, f.revision) for f in listing.files] == [("a.pdf", None)]

    async def test_a_paper_document_without_a_hash_is_exported_with_no_revision(
        self, account: DropboxAccount
    ) -> None:
        page = {
            "entries": [
                {
                    ".tag": "file",
                    "name": "x.PAPER",
                    "id": "id:x",
                    "is_downloadable": False,
                    "export_info": {"export_as": "html", "export_options": ["markdown"]},
                }
            ],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=page))

        listing = await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert [(f.name, f.revision) for f in listing.files] == [("x.md", None)]

    async def test_a_subfolder_that_cannot_be_listed_makes_the_listing_incomplete(
        self, account: DropboxAccount
    ) -> None:
        top = {
            "entries": [
                {".tag": "folder", "name": "Policies", "id": "id:sub"},
                {".tag": "file", "name": "a.pdf", "id": "id:a", "is_downloadable": True, "size": 1},
            ],
            "cursor": "c",
            "has_more": False,
        }
        account.queue(
            "files/list_folder",
            httpx.Response(200, json=top),
            httpx.Response(403, json={"error": {".tag": "no_permission"}}),
        )

        listing = await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert not listing.complete
        assert listing.problems == [
            "The folder Policies could not be listed: "
            "Dropbox denied access to a folder's files (no_permission)."
        ]
        assert [f.name for f in listing.files] == ["a.pdf"]

    async def test_a_credential_refusal_on_a_subfolder_page_is_not_a_listing_problem(
        self, account: DropboxAccount
    ) -> None:
        top = {
            "entries": [{".tag": "folder", "name": "Policies", "id": "id:sub"}],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=top), invalid_access_token())

        with pytest.raises(SourceCredentialRefused):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    @pytest.mark.parametrize(
        ("answer", "message"),
        [
            (conflict("path", "not_found"), "There is no folder /Handbook in this Dropbox"),
            (conflict("path", "not_folder"), "/Handbook is a file, not a folder."),
        ],
    )
    async def test_a_configured_folder_that_vanished_since_the_cursor_is_the_named_refusal(
        self, account: DropboxAccount, answer: httpx.Response, message: str
    ) -> None:
        account.queue("files/list_folder", answer)

        with pytest.raises(BadRequestError, match=message):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    async def test_another_conflict_on_a_configured_folder_is_raised(
        self, account: DropboxAccount
    ) -> None:
        account.queue("files/list_folder", conflict("path", "malformed_path"))

        with pytest.raises(ExternalServiceError):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    @pytest.mark.parametrize("bad", [None, "id:../x", "ns:5", "x" * 5])
    async def test_an_id_dropbox_answers_that_is_not_an_id_is_not_used(
        self, account: DropboxAccount, bad: str | None
    ) -> None:
        entry: dict[str, object] = {".tag": "folder", "name": "Odd"}
        if bad is not None:
            entry["id"] = bad
        page = {"entries": [entry], "cursor": "c", "has_more": False}
        account.queue("files/list_folder", httpx.Response(200, json=page))

        with pytest.raises(ExternalServiceError, match="an id this connector does not recognise"):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    async def test_a_page_this_connector_cannot_read_is_refused_without_quoting_it(
        self, account: DropboxAccount
    ) -> None:
        account.queue("files/list_folder", httpx.Response(200, json={"entries": "secret-body"}))

        with pytest.raises(ExternalServiceError) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert "secret-body" not in caught.value.message
        assert "could not read" in caught.value.message

    async def test_a_parent_rename_changes_no_revision_and_no_id(
        self, account: DropboxAccount
    ) -> None:
        before = {
            f.source_path: f.revision
            for f in (await _connector(account).list_files(CONFIG, CREDENTIAL)).files
        }
        account.rename("sub", "Rules")

        after = {
            f.source_path: f.revision
            for f in (await _connector(account).list_files(CONFIG, CREDENTIAL)).files
        }

        assert before == after

    async def test_a_cloud_only_file_is_listed_under_its_own_name_with_no_revision(
        self, account: DropboxAccount
    ) -> None:
        account.add(
            "budget",
            "Budget.docx",
            parent="handbook",
            cloud_only=True,
            content=b"x",
            export_options=["docx", "pdf"],
        )
        account.add(
            "template",
            "Quarterly.papert",
            parent="handbook",
            cloud_only=True,
            content=b"x",
            export_options=["markdown"],
        )
        account.add(
            "html",
            "Plain.paper",
            parent="handbook",
            paper=True,
            content=b"x",
            export_options=["html"],
        )
        config = {"folders": ["/Handbook"], "include": ["*.docx", "*.papert", "*.paper"]}

        listing = await _connector(account).list_files(config, CREDENTIAL)

        assert {
            f.name: f.revision for f in listing.files if f.name not in ("Leave.docx", "Intro.md")
        } == {
            "Budget.docx": None,
            "Quarterly.papert": None,
            "Plain.paper": None,
        }


class TestFetch:
    async def test_a_file_is_downloaded_by_id(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        guide = next(f for f in listing.files if f.name == "Guide.pdf")
        account.requests.clear()

        assert await _fetch(connector, guide, tmp_path) == b"The guide."

        request = account.requests[-1]
        assert request.url.host == "content.dropboxapi.com"
        assert request.url.path == "/2/files/download"
        assert json.loads(request.headers["dropbox-api-arg"]) == {"path": "id:guide"}

    async def test_a_paper_document_is_exported_as_markdown_and_gets_the_editors_text(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        intro = next(f for f in listing.files if f.name == "Intro.md")
        account.edit_paper("intro", "# Intro, edited\n")

        assert await _fetch(connector, intro, tmp_path) == b"# Intro, edited\n"

        request = account.requests[-1]
        assert request.url.path == "/2/files/export"
        assert json.loads(request.headers["dropbox-api-arg"]) == {
            "path": "id:intro",
            "export_format": "markdown",
        }

    @pytest.mark.security
    async def test_a_cloud_only_file_fails_before_any_request_with_its_name(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        account.add(
            "budget",
            "Budget.docx",
            parent="handbook",
            cloud_only=True,
            content=b"x",
            export_options=["docx"],
        )
        connector = _connector(account)
        listing = await connector.list_files(
            {"folders": ["/Handbook"], "include": ["*.docx"]}, CREDENTIAL
        )
        budget = next(f for f in listing.files if f.name == "Budget.docx")
        account.requests.clear()

        with pytest.raises(BadRequestError) as caught:
            await _fetch(connector, budget, tmp_path)

        assert caught.value.message == (
            "Budget.docx is a Dropbox cloud document that opens only in the browser, and a "
            "Dropbox source reads only Dropbox Paper documents among those. Leave it out with "
            "an exclude pattern, or keep a downloadable copy in Dropbox."
        )
        assert account.requests == []

    async def test_download_answering_unsupported_file_is_the_cloud_document_failure(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        guide = next(f for f in listing.files if f.name == "Guide.pdf")
        account.queue("files/download", conflict("unsupported_file"))

        with pytest.raises(BadRequestError, match="Dropbox cloud document"):
            await _fetch(connector, guide, tmp_path)

    async def test_a_file_deleted_since_the_listing_is_withdrawn(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        guide = next(f for f in listing.files if f.name == "Guide.pdf")
        account.delete("guide")

        with pytest.raises(
            WithdrawnFile, match=re.escape("Guide.pdf was deleted from Dropbox before it was read.")
        ):
            await _fetch(connector, guide, tmp_path)

    @pytest.mark.parametrize("tag", ["non_exportable", "invalid_export_format"])
    async def test_an_export_dropbox_refuses_is_a_per_file_failure(
        self, account: DropboxAccount, tmp_path: Path, tag: str
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        intro = next(f for f in listing.files if f.name == "Intro.md")
        account.queue("files/export", conflict(tag))

        with pytest.raises(
            BadRequestError, match=rf"Dropbox would not export Intro.md as Markdown \({tag}\)."
        ):
            await _fetch(connector, intro, tmp_path)

    async def test_any_other_conflict_is_raised_as_it_is(
        self, account: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        guide = next(f for f in listing.files if f.name == "Guide.pdf")
        account.queue("files/download", conflict("path", "restricted_content"))

        with pytest.raises(
            ExternalServiceError, match=r"could not complete the request for Guide.pdf"
        ):
            await _fetch(connector, guide, tmp_path)

    async def test_an_export_retry_error_is_retried(
        self, account: DropboxAccount, tmp_path: Path, sleeps: list[float]
    ) -> None:
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        intro = next(f for f in listing.files if f.name == "Intro.md")
        account.queue("files/export", conflict("retry_error"))

        assert await _fetch(connector, intro, tmp_path) == b"# Intro\n"
        assert sleeps == [0.0]

    async def test_a_listed_size_over_the_cap_is_refused_before_any_request(
        self, account: DropboxAccount, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
        big = _file(account, "big", "Big.pdf", size=3 * 1024 * 1024)

        with pytest.raises(
            BadRequestError,
            match=re.escape("Big.pdf is 3 MB, and a synced file may be at most 1 MB."),
        ):
            await _fetch(_connector(account), big, tmp_path)

        assert account.requests == []

    async def test_a_body_over_the_cap_is_refused_while_streaming(
        self, account: DropboxAccount, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
        connector = _connector(account)
        listing = await connector.list_files(CONFIG, CREDENTIAL)
        intro = next(f for f in listing.files if f.name == "Intro.md")
        account.edit_paper("intro", "x" * (2 * 1024 * 1024))

        with pytest.raises(BadRequestError, match=re.escape("Intro.md is larger than the 1 MB")):
            await _fetch(connector, intro, tmp_path)


class TestRetries:
    async def test_the_retry_after_header_wins_over_the_body(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        response = throttled(5)
        account.queue("files/list_folder", response)

        await _names(_connector(account))

        assert sleeps == [5.0]

    async def test_the_body_retry_after_is_used_without_a_header(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        account.queue("files/list_folder", throttled(9, header=False))

        await _names(_connector(account))

        assert sleeps == [9.0]

    async def test_a_wait_is_capped_at_five_minutes(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        account.queue("files/list_folder", throttled(3600), throttled(3600, header=False))

        await _names(_connector(account))

        assert sleeps == [300.0, 300.0]

    async def test_with_no_hint_the_backoff_doubles(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        class Slow(DropboxConnector):
            RETRY_BACKOFF = 1.0

        account.queue("files/list_folder", server_error(500), server_error(502), server_error(504))

        await _names(Slow(transport=httpx.MockTransport(account.handler)))

        assert sleeps == [1.0, 2.0, 4.0]

    async def test_a_body_that_is_not_an_error_shape_gives_no_hint(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        account.queue(
            "files/list_folder",
            httpx.Response(429, json={"error": "nope"}),
            httpx.Response(503, json=["list"]),
            httpx.Response(429, json={"error": {"retry_after": "soon"}}),
        )

        await _names(_connector(account))

        assert sleeps == [0.0, 0.0, 0.0]

    async def test_it_gives_up_after_four_attempts_with_our_sentence(
        self, account: DropboxAccount, sleeps: list[float]
    ) -> None:
        account.queue("files/list_folder", *[throttled(1) for _ in range(4)])

        with pytest.raises(
            ExternalServiceError,
            match=re.escape(
                "Dropbox stayed unavailable or kept throttling a folder's files after 4 attempts."
            ),
        ):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    async def test_a_transport_error_names_only_its_type(self, account: DropboxAccount) -> None:
        account.queue("files/list_folder", *[httpx.ConnectError("secret-host") for _ in range(4)])

        with pytest.raises(ExternalServiceError) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert (
            caught.value.message
            == "Dropbox could not be reached for a folder's files (ConnectError)."
        )

    async def test_the_sign_in_survives_a_transport_error(self, account: DropboxAccount) -> None:
        account.queue("oauth2/token", httpx.ConnectError("down"))

        assert "Guide.pdf" in await _names(_connector(account))

    @pytest.mark.security
    async def test_the_request_id_reaches_the_log_and_never_a_message(
        self, account: DropboxAccount, caplog: pytest.LogCaptureFixture
    ) -> None:
        account.queue("files/list_folder", httpx.Response(400, text="Invalid cursor sl.secret"))

        with caplog.at_level(logging.WARNING), pytest.raises(ExternalServiceError) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert "req-0123456789abcdef" in caplog.text
        assert "req-0123456789abcdef" not in caught.value.message
        assert "sl.secret" not in caplog.text + caught.value.message
        assert REFRESH_TOKEN not in caplog.text

    async def test_any_other_status_names_only_the_number(self, account: DropboxAccount) -> None:
        account.queue("files/list_folder", httpx.Response(418, text="I'm a teapot"))

        with pytest.raises(
            ExternalServiceError,
            match=re.escape("Dropbox answered HTTP 418 when a folder's files."),
        ) as caught:
            await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert "teapot" not in caught.value.message

    async def test_a_403_without_a_tag_names_the_status(self, account: DropboxAccount) -> None:
        account.queue("files/list_folder", httpx.Response(403, text="forbidden"))

        with pytest.raises(BadRequestError, match=r"\(HTTP 403\)"):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    async def test_a_conflict_with_no_tag_says_so(self, account: DropboxAccount) -> None:
        account.queue("files/list_folder", httpx.Response(409, text="plain"))

        with pytest.raises(
            ExternalServiceError, match=r"could not complete the request for a folder.s files"
        ):
            await _connector(account).list_files(CONFIG, CREDENTIAL)

    @pytest.mark.parametrize(
        "body", [{"error": {".tag": "Not A Tag!"}}, {"error": "text"}, {"error": {".tag": 5}}]
    )
    async def test_a_tag_that_is_not_a_plain_tag_is_never_repeated(
        self, account: DropboxAccount, body: dict[str, object]
    ) -> None:
        account.queue("files/list_folder", httpx.Response(409, json=body))

        with pytest.raises(
            ExternalServiceError, match=r"could not complete the request for a folder.s files"
        ):
            await _connector(account).list_files(CONFIG, CREDENTIAL)


class TestCheck:
    async def test_it_signs_in_and_asks_each_folder_for_one_entry(
        self, account: DropboxAccount
    ) -> None:
        account.add("policies", "Policies2")
        config = {"folders": ["/Handbook", "/Policies2"]}

        result = await _connector(account).check(config, CREDENTIAL)

        assert result == ConnectionCheck(ok=True)
        limits = [
            json.loads(r.content)["limit"]
            for r in account.requests
            if r.url.path.endswith("/list_folder")
        ]
        assert limits == [1, 1]

    async def test_a_refused_credential_is_a_finding(self, account: DropboxAccount) -> None:
        account.queue("oauth2/token", invalid_grant())

        result = await _connector(account).check(CONFIG, CREDENTIAL)

        assert result.ok is False
        assert "no longer accepts the refresh token" in result.findings[0]

    async def test_a_missing_folder_is_a_finding(self, account: DropboxAccount) -> None:
        result = await _connector(account).check({"folders": ["/Nope"]}, CREDENTIAL)

        assert result.ok is False
        assert result.findings[0].startswith("There is no folder /Nope in this Dropbox")

    async def test_a_source_with_no_credential_is_a_finding(self, account: DropboxAccount) -> None:
        result = await _connector(account).check(CONFIG, None)

        assert result.ok is False
        assert "no credential" in result.findings[0]

    async def test_aclose_is_safe_twice_and_before_a_session(self, account: DropboxAccount) -> None:
        connector = _connector(account)
        await connector.aclose()
        await _names(connector)
        await connector.aclose()
        await connector.aclose()


TEAM_CONFIG = {"folders": ["/Team dir", "/Projects"], "space": "team"}
_PATH_ROOT = json.dumps({".tag": "root", "root": TEAM_ROOT_NAMESPACE})
_A_PAGE_WITH_A_SUBFOLDER = {
    "entries": [{".tag": "folder", "name": "Sub", "id": "id:teamsub", "path_lower": "/x"}],
    "cursor": "c",
    "has_more": False,
}
_TEAM_ROOT_FILES = {"Plan.pdf", "Minutes.md", "Roadmap.pdf", "Team rules.md"}
_HOME_FILES = {"Guide.pdf", "FAQ.md", "Leave.docx", "Intro.md", "Home note.md"}


@pytest.fixture
def team(account: DropboxAccount) -> DropboxAccount:
    """A team member as the live probes found one (factbase 6.12).

    The member's home (holding /Handbook and a loose file) is the folder `Dawid W` in
    the team root, listed there next to two team folders they can open, one whose access
    was removed, and a loose file at the team's top.
    """
    account.add("homenote", "Home note.md", parent="root", content=b"My own note.")
    account.team_space()
    account.add_team_folder("teamdir", "Team dir")
    account.add("plan", "Plan.pdf", parent="teamdir", content=b"The plan.")
    account.add_paper("minutes", "Minutes.paper", "# Minutes\n", parent="teamdir")
    account.add_team_folder("projects", "Projects")
    account.add("roadmap", "Roadmap.pdf", parent="projects", content=b"The roadmap.")
    account.add("rules", "Team rules.md", parent="team-root", content=b"Team rules.")
    account.add_team_folder("scoped", "Scoped dir", hidden=True)
    account.add("secret", "Secret.pdf", parent="scoped", content=b"Not for this member.")
    return account


def _files_requests(account: DropboxAccount) -> list[httpx.Request]:
    return [r for r in account.requests if r.url.path.startswith("/2/files/")]


def _listed(account: DropboxAccount) -> list[str]:
    return [
        json.loads(r.content)["path"]
        for r in account.requests
        if r.url.path == "/2/files/list_folder"
    ]


class TestSpaceConfig:
    def test_space_defaults_to_personal(self) -> None:
        assert DropboxConfig.model_validate(CONFIG).space == "personal"

    async def test_an_unknown_space_is_refused_on_its_field(self) -> None:
        refusal = await DropboxConnector().validate_config({**CONFIG, "space": "admin"})

        assert refusal is not None
        assert refusal.field == "space"

    def test_the_form_draws_space_with_its_labels(self) -> None:
        space = DropboxConfig.model_json_schema()["properties"]["space"]

        assert space["enum"] == ["personal", "team"]
        assert space["default"] == "personal"
        assert space["x-enum-labels"] == {"personal": "Personal", "team": "Team space"}


class TestPersonalSpaceIsUnchanged:
    async def test_a_personal_sync_asks_nothing_new_and_sends_no_path_root(
        self, team: DropboxAccount, tmp_path: Path
    ) -> None:
        """A team member's personal source still reads their home, exactly as before."""
        connector = _connector(team)
        for config in (CONFIG, {**CONFIG, "space": "personal"}):
            version = await connector.remote_version(config, CREDENTIAL, None)
            listing = await connector.list_files(config, CREDENTIAL)
            for file in listing.files:
                await connector.download_file(file, tmp_path, config=config, credential=CREDENTIAL)
            assert await connector.check(config, CREDENTIAL) == ConnectionCheck(ok=True)

            assert version.startswith("dropbox/1 ")
            assert len(version.split(" ")) == 2
            assert "Guide.pdf" in {f.name for f in listing.files}
            assert {f.source_path for f in listing.files} >= {"dropbox://id:guide"}
        assert not any(p.startswith("users/") for p in team.paths())
        assert not any("dropbox-api-path-root" in r.headers for r in team.requests)

    async def test_a_personal_check_on_a_credential_without_account_info_passes(
        self, team: DropboxAccount
    ) -> None:
        team.granted_scopes = ("files.metadata.read", "files.content.read")

        assert await _connector(team).check(CONFIG, CREDENTIAL) == ConnectionCheck(ok=True)


class TestWhichSpaceReadsWhat:
    """A file belongs to the space whose listing returns it; Team space does not read the
    member's own folder. (A folder shared into both the own folder and a team folder is
    listed by both, under one id, so it is one document.)"""

    async def test_team_slash_reads_the_team_folders_and_top_files_but_not_the_own_folder(
        self, team: DropboxAccount
    ) -> None:
        listing = await _connector(team).list_files({"folders": ["/"], "space": "team"}, CREDENTIAL)

        assert listing.complete is True
        assert {f.name for f in listing.files} == _TEAM_ROOT_FILES
        assert "id:memberhomefolder" not in _listed(team), "the own folder was entered"

    async def test_personal_slash_reads_the_own_folder_and_not_the_team_top(
        self, team: DropboxAccount
    ) -> None:
        listing = await _connector(team).list_files({"folders": ["/"]}, CREDENTIAL)

        assert {f.name for f in listing.files} == _HOME_FILES
        assert not any("dropbox-api-path-root" in r.headers for r in team.requests)

    async def test_the_spaces_list_different_files_here_and_paths_are_ids(
        self, team: DropboxAccount
    ) -> None:
        personal = await _connector(team).list_files({"folders": ["/"]}, CREDENTIAL)
        shared = await _connector(team).list_files({"folders": ["/"], "space": "team"}, CREDENTIAL)

        personal_paths = {f.source_path for f in personal.files}
        team_paths = {f.source_path for f in shared.files}
        assert personal_paths.isdisjoint(team_paths)
        assert "dropbox://id:rules" in team_paths
        assert "dropbox://id:homenote" in personal_paths
        assert all(p.startswith("dropbox://id:") for p in personal_paths | team_paths)

    async def test_a_file_reachable_from_both_views_would_still_be_one_document(
        self, team: DropboxAccount
    ) -> None:
        """Ids are the same under either root (6.12 P4/P5), so the address is too."""
        team.add("both", "Shared.md", parent="handbook", content=b"x")
        personal = await _connector(team).list_files(CONFIG, CREDENTIAL)
        # Dropbox naming no own folder is the one case where Team `/` reads the home too.
        team.home_path = None
        team_view = await _connector(team).list_files(
            {"folders": ["/"], "space": "team"}, CREDENTIAL
        )

        mine = {f.name: f.source_path for f in personal.files}
        theirs = {f.name: f.source_path for f in team_view.files}
        assert mine["Shared.md"] == theirs["Shared.md"] == "dropbox://id:both"

    @pytest.mark.parametrize("folder", ["/Dawid W", "/dawid w/Handbook", "/DAWID W/Handbook/"])
    async def test_a_team_folder_in_the_own_folder_is_refused_before_any_file_request(
        self, team: DropboxAccount, folder: str
    ) -> None:
        config = {"folders": ["/Team dir", folder], "space": "team"}
        shown = folder.rstrip("/")
        message = (
            f"{shown} is your own Dropbox folder or inside it, which Team space leaves out. "
            "Read it with a Personal space source, using the same path."
        )

        with pytest.raises(BadRequestError) as remote:
            await _connector(team).remote_version(config, CREDENTIAL, None)
        with pytest.raises(BadRequestError) as listed:
            await _connector(team).list_files(config, CREDENTIAL)
        checked = await _connector(team).check(config, CREDENTIAL)

        assert remote.value.message == listed.value.message == message
        assert checked == ConnectionCheck(ok=False, findings=[message])
        assert _files_requests(team) == []

    async def test_a_folder_that_only_starts_like_the_own_folder_is_a_team_folder(
        self, team: DropboxAccount
    ) -> None:
        team.add_team_folder("lookalike", "Dawid Ws")
        team.add("look", "Look.md", parent="lookalike", content=b"x")

        listing = await _connector(team).list_files(
            {"folders": ["/Dawid Ws"], "space": "team"}, CREDENTIAL
        )

        assert [f.name for f in listing.files] == ["Look.md"]

    @pytest.mark.security
    async def test_a_refused_own_folder_name_with_a_format_character_is_not_repeated(
        self, team: DropboxAccount
    ) -> None:
        folder = "/Dawid W/Notes‮"

        result = await _connector(team).check({"folders": [folder], "space": "team"}, CREDENTIAL)

        assert result.findings == [
            "This folder is your own Dropbox folder or inside it, which Team space leaves "
            "out. Read it with a Personal space source, using the same path."
        ]

    @pytest.mark.security
    @pytest.mark.parametrize(
        "name",
        [
            "Dawid\u202e W",  # right-to-left override
            "Dari\u200cush",  # zero-width non-joiner, common in Persian names
            "Dawid\u200f W",  # right-to-left mark
            "Dawid\u00ad W",  # soft hyphen
        ],
    )
    async def test_an_own_folder_that_cannot_be_shown_is_still_left_out(
        self, team: DropboxAccount, name: str
    ) -> None:
        """Whether the name can be shown decides the sentence, never the filter."""
        team.rename_member_folder(name)
        config = {"folders": ["/"], "space": "team"}

        listing = await _connector(team).list_files(config, CREDENTIAL)
        result = await _connector(team).check(config, CREDENTIAL)
        refused = await _connector(team).check(
            {"folders": [f"/{name}/Handbook"], "space": "team"}, CREDENTIAL
        )

        assert {f.name for f in listing.files} == _TEAM_ROOT_FILES
        assert "id:memberhomefolder" not in _listed(team)
        assert result == ConnectionCheck(ok=True)
        assert refused.findings == [
            "This folder is your own Dropbox folder or inside it, which Team space leaves "
            "out. Read it with a Personal space source, using the same path."
        ]

    @pytest.mark.parametrize("home_path", [None, "", "Dawid W"])
    async def test_an_own_folder_dropbox_does_not_name_leaves_nothing_out(
        self, team: DropboxAccount, home_path: str | None
    ) -> None:
        team.home_path = home_path
        config = {"folders": ["/"], "space": "team"}

        listing = await _connector(team).list_files(config, CREDENTIAL)
        result = await _connector(team).check(config, CREDENTIAL)

        assert {f.name for f in listing.files} == _TEAM_ROOT_FILES | _HOME_FILES
        assert result == ConnectionCheck(ok=True)

    @pytest.mark.parametrize(
        ("own", "configured"),
        [
            ("Straße", "/STRASSE/Notes"),  # ß casefolds to ss
            ("Οδος", "/ΟΔΟΣ/Notes"),  # final sigma
            ("José", "/Jose\u0301/Notes"),  # the same name, decomposed (NFD)
        ],
    )
    async def test_the_own_folder_is_matched_as_dropbox_matches_names(
        self, team: DropboxAccount, own: str, configured: str
    ) -> None:
        team.rename_member_folder(own)

        result = await _connector(team).check(
            {"folders": [configured], "space": "team"}, CREDENTIAL
        )

        assert result.findings == [
            f"{configured} is your own Dropbox folder or inside it, which Team space leaves "
            "out. Read it with a Personal space source, using the same path."
        ]

    @pytest.mark.parametrize("listed", ["STRASSE", "Strasse"])
    async def test_the_root_listing_skips_the_own_folder_however_its_name_is_cased(
        self, team: DropboxAccount, listed: str
    ) -> None:
        """Dropbox may list the folder in another case or form than `home_path` gives."""
        team.rename_member_folder(listed)
        team.home_path = "/Straße"

        listing = await _connector(team).list_files({"folders": ["/"], "space": "team"}, CREDENTIAL)

        assert {f.name for f in listing.files} == _TEAM_ROOT_FILES

    async def test_without_a_separate_team_space_nothing_is_left_out(
        self, account: DropboxAccount
    ) -> None:
        config = {"folders": ["/"], "space": "team"}

        listing = await _connector(account).list_files(config, CREDENTIAL)
        result = await _connector(account).check(config, CREDENTIAL)

        assert "Guide.pdf" in {f.name for f in listing.files}
        assert result == ConnectionCheck(ok=True)

    async def test_a_change_in_the_own_folder_only_makes_team_slash_list_again(
        self, team: DropboxAccount
    ) -> None:
        """The recursive root cursor sees it; the listing that follows still leaves it out."""
        config = {"folders": ["/"], "space": "team"}
        version = await _connector(team).remote_version(config, CREDENTIAL, None)
        team.edit("faq", b"Edited in my own folder.")

        assert await _connector(team).remote_version(config, CREDENTIAL, version) != version
        listing = await _connector(team).list_files(config, CREDENTIAL)
        assert {f.name for f in listing.files} == _TEAM_ROOT_FILES


class TestTeamSpace:
    @pytest.mark.security
    async def test_a_credential_without_account_info_is_refused_before_any_file_request(
        self, team: DropboxAccount
    ) -> None:
        team.granted_scopes = ("files.metadata.read", "files.content.read")
        message = (
            "The Dropbox app is missing the account_info.read permission. Add it on the "
            "app's Permissions tab, submit, then authorize the app again from the Vault."
        )

        with pytest.raises(SourceCredentialRefused) as remote:
            await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, None)
        with pytest.raises(SourceCredentialRefused) as listed:
            await _connector(team).list_files(TEAM_CONFIG, CREDENTIAL)
        checked = await _connector(team).check(TEAM_CONFIG, CREDENTIAL)

        assert remote.value.message == listed.value.message == message
        assert checked == ConnectionCheck(ok=False, findings=[message])
        assert _files_requests(team) == []

    @pytest.mark.security
    async def test_a_root_that_changed_during_the_run_is_our_sentence_and_ends_the_listing(
        self, team: DropboxAccount, caplog: pytest.LogCaptureFixture
    ) -> None:
        connector = _connector(team)
        await connector.remote_version(TEAM_CONFIG, CREDENTIAL, None)
        team.root_namespace_id = "3170150555"

        with caplog.at_level(logging.WARNING), pytest.raises(ExternalServiceError) as caught:
            await connector.list_files(TEAM_CONFIG, CREDENTIAL)

        assert caught.value.message == (
            "The Dropbox account's team space changed while this source was read. "
            "The next sync reads it again."
        )
        assert "req-0123456789abcdef" in caplog.text
        for vendor in ("home_namespace_id", "Dawid W", "3170150555", HOME_NAMESPACE):
            assert vendor not in caught.value.message
            assert vendor not in caplog.text

    async def test_a_root_that_changed_inside_a_subfolder_listing_is_not_a_partial_listing(
        self, team: DropboxAccount
    ) -> None:
        """One refusal for the whole root, never a listing that removes nothing forever."""
        connector = _connector(team)
        await connector.remote_version(TEAM_CONFIG, CREDENTIAL, None)
        team.queue("files/list_folder", httpx.Response(200, json=_A_PAGE_WITH_A_SUBFOLDER))
        team.root_namespace_id = "3170150555"

        with pytest.raises(ExternalServiceError, match="team space changed"):
            await connector.list_files({"folders": ["/Team dir"], "space": "team"}, CREDENTIAL)

    async def test_an_account_answer_this_connector_cannot_read_is_refused(
        self, team: DropboxAccount
    ) -> None:
        team.queue(
            "users/get_current_account",
            httpx.Response(
                200,
                json={
                    "root_info": {
                        ".tag": "team",
                        "root_namespace_id": "not-digits",
                        "home_namespace_id": HOME_NAMESPACE,
                    }
                },
            ),
        )

        with pytest.raises(ExternalServiceError, match="could not read"):
            await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, None)
        assert _files_requests(team) == []

    @pytest.mark.parametrize("folder", ["/Nope", "/Scoped dir"])
    async def test_a_missing_team_folder_is_named_in_team_space_words(
        self, team: DropboxAccount, folder: str
    ) -> None:
        with pytest.raises(BadRequestError) as caught:
            await _connector(team).list_files({"folders": [folder], "space": "team"}, CREDENTIAL)

        assert caught.value.message == (
            f"There is no folder {folder} among your team's shared folders, or the Dropbox "
            "account this source reads cannot open it. Name a team folder from the top, "
            "e.g. /Marketing; your own Dropbox folder is read by Personal space."
        )

    async def test_folders_the_member_cannot_open_are_not_entered_and_the_listing_is_complete(
        self, team: DropboxAccount
    ) -> None:
        team.add_team_folder("locked", "Locked", no_access=True)
        team.add("inside", "Inside.pdf", parent="locked", content=b"x")

        listing = await _connector(team).list_files({"folders": ["/"], "space": "team"}, CREDENTIAL)

        assert listing.complete is True
        assert listing.problems == []
        names = {f.name for f in listing.files}
        assert names == _TEAM_ROOT_FILES
        assert "id:locked" not in _listed(team)

    async def test_a_traverse_only_folder_is_entered(self, account: DropboxAccount) -> None:
        """It leads to children the account may open, so it is walked like any folder."""
        folder = {".tag": "folder", "name": "Policies", "id": "id:sub", "path_lower": "/x"}
        page = {
            "entries": [{**folder, "sharing_info": {"traverse_only": True, "no_access": False}}],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=page))

        listing = await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert listing.complete is True
        assert [f.name for f in listing.files] == ["Leave.docx"]

    async def test_a_no_access_folder_is_skipped_in_a_personal_space_too(
        self, account: DropboxAccount
    ) -> None:
        team_meta = {".tag": "folder", "name": "Locked", "id": "id:locked", "path_lower": "/x"}
        page = {
            "entries": [{**team_meta, "sharing_info": {"no_access": True}}],
            "cursor": "c",
            "has_more": False,
        }
        account.queue("files/list_folder", httpx.Response(200, json=page))

        listing = await _connector(account).list_files(CONFIG, CREDENTIAL)

        assert listing.complete is True
        assert listing.files == []

    @pytest.mark.parametrize(
        "previous",
        [
            "dropbox/1 {c1} {c2}",
            "dropbox-team/1 3170150555 {c1} {c2}",
            "dropbox-team/1 notdigits {c1} {c2}",
            f"dropbox-team/1 {TEAM_ROOT_NAMESPACE} {{c1}}",
            f"dropbox-team/2 {TEAM_ROOT_NAMESPACE} {{c1}} {{c2}}",
        ],
    )
    async def test_a_version_from_another_space_or_root_is_never_sent_to_dropbox(
        self, team: DropboxAccount, previous: str
    ) -> None:
        cursor = "AAAAAAAAAAAAAAAA"

        version = await _connector(team).remote_version(
            TEAM_CONFIG, CREDENTIAL, previous.format(c1=cursor, c2=cursor)
        )

        assert version.startswith(f"dropbox-team/1 {TEAM_ROOT_NAMESPACE} ")
        assert "files/list_folder/continue" not in team.paths()

    async def test_a_team_version_under_a_personal_config_is_never_sent_to_dropbox(
        self, team: DropboxAccount
    ) -> None:
        stored = await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, None)
        team.requests.clear()
        config = {"folders": ["/Handbook", "/Policies"]}
        team.add("policies", "Policies")

        version = await _connector(team).remote_version(config, CREDENTIAL, stored)

        assert version.startswith("dropbox/1 ")
        assert "files/list_folder/continue" not in team.paths()

    async def test_a_team_sync_asks_for_the_account_once_and_roots_every_file_request(
        self, team: DropboxAccount, tmp_path: Path
    ) -> None:
        connector = _connector(team)

        version = await connector.remote_version(TEAM_CONFIG, CREDENTIAL, None)
        listing = await connector.list_files(TEAM_CONFIG, CREDENTIAL)
        fetched = {
            file.name: (
                await connector.download_file(
                    file, tmp_path, config=TEAM_CONFIG, credential=CREDENTIAL
                )
            ).read_bytes()
            for file in listing.files
        }

        parts = version.split(" ")
        assert parts[:2] == ["dropbox-team/1", TEAM_ROOT_NAMESPACE]
        assert len(parts) == 4
        assert team.paths().count("users/get_current_account") == 1
        files = _files_requests(team)
        assert {r.url.path.removeprefix("/2/") for r in files} == {
            "files/list_folder/get_latest_cursor",
            "files/list_folder",
            "files/download",
            "files/export",
        }
        assert all(r.headers["dropbox-api-path-root"] == _PATH_ROOT for r in files)
        assert fetched["Plan.pdf"] == b"The plan."
        assert fetched["Minutes.md"] == b"# Minutes\n"
        assert fetched["Roadmap.pdf"] == b"The roadmap."

    async def test_team_pages_continue_under_the_same_root(self, team: DropboxAccount) -> None:
        team.page_size = 1

        listing = await _connector(team).list_files(TEAM_CONFIG, CREDENTIAL)

        assert "files/list_folder/continue" in team.paths()
        assert all(r.headers["dropbox-api-path-root"] == _PATH_ROOT for r in _files_requests(team))
        assert {"Plan.pdf", "Roadmap.pdf"} <= {f.name for f in listing.files}

    async def test_quiet_team_cursors_answer_the_previous_version_back(
        self, team: DropboxAccount
    ) -> None:
        version = await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, None)
        team.requests.clear()

        again = await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, version)

        assert again == version
        assert team.paths("api.dropboxapi.com") == [
            "oauth2/token",
            "users/get_current_account",
            "files/list_folder/continue",
            "files/list_folder/continue",
        ]

    @pytest.mark.parametrize("change", ["team folder", "another team folder", "paper"])
    async def test_a_change_in_a_team_folder_gives_a_fresh_version(
        self, team: DropboxAccount, change: str
    ) -> None:
        version = await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, None)
        {
            "team folder": lambda: team.add("new", "New.pdf", parent="teamdir", content=b"n"),
            "another team folder": lambda: team.edit("roadmap", b"Edited."),
            "paper": lambda: (team.edit_paper("minutes", "new"), team.save_paper("minutes")),
        }[change]()

        assert await _connector(team).remote_version(TEAM_CONFIG, CREDENTIAL, version) != version

    async def test_team_folders_are_read_by_path_from_the_team_top(
        self, team: DropboxAccount
    ) -> None:
        listing = await _connector(team).list_files(TEAM_CONFIG, CREDENTIAL)

        assert _listed(team)[:1] == ["/Team dir"]
        assert "/Projects" in _listed(team)
        paths = {f.name: f.source_path for f in listing.files}
        assert paths == {
            "Plan.pdf": "dropbox://id:plan",
            "Minutes.md": "dropbox://id:minutes",
            "Roadmap.pdf": "dropbox://id:roadmap",
        }

    async def test_a_team_check_roots_its_requests(self, team: DropboxAccount) -> None:
        result = await _connector(team).check(TEAM_CONFIG, CREDENTIAL)

        assert result == ConnectionCheck(ok=True)
        assert all(r.headers["dropbox-api-path-root"] == _PATH_ROOT for r in _files_requests(team))

    async def test_a_team_check_without_a_separate_root_roots_in_the_home(
        self, account: DropboxAccount
    ) -> None:
        result = await _connector(account).check({**CONFIG, "space": "team"}, CREDENTIAL)

        assert result == ConnectionCheck(ok=True)
        root = json.dumps({".tag": "root", "root": HOME_NAMESPACE})
        assert all(r.headers["dropbox-api-path-root"] == root for r in _files_requests(account))

    async def test_one_connector_never_carries_the_team_root_into_a_personal_call(
        self, team: DropboxAccount
    ) -> None:
        connector = _connector(team)
        await connector.list_files(TEAM_CONFIG, CREDENTIAL)
        team.requests.clear()

        await connector.list_files(CONFIG, CREDENTIAL)

        assert _files_requests(team)
        assert not any("dropbox-api-path-root" in r.headers for r in team.requests)
        team.requests.clear()

        await connector.list_files(TEAM_CONFIG, CREDENTIAL)

        assert "users/get_current_account" not in team.paths()
        assert all(r.headers["dropbox-api-path-root"] == _PATH_ROOT for r in _files_requests(team))


class TestPersonalSpaceTakesTheRealPath:
    """On a team account the own folder shows as /Dawid W, while Personal reads it as /.

    A folder is tried exactly as typed; only when Dropbox has no such folder is the
    account asked, once per sync, whether the path starts with the own folder's name.
    """

    @pytest.mark.parametrize(
        ("folder", "names"),
        [
            ("/Dawid W", _HOME_FILES),
            ("/Dawid W/Handbook", _HOME_FILES - {"Home note.md"}),
            ("/dawid w/HANDBOOK", _HOME_FILES - {"Home note.md"}),
        ],
    )
    async def test_the_own_folders_name_is_accepted_without_a_path_root(
        self, team: DropboxAccount, folder: str, names: set[str]
    ) -> None:
        config = {"folders": [folder]}
        connector = _connector(team)

        version = await connector.remote_version(config, CREDENTIAL, None)
        listing = await connector.list_files(config, CREDENTIAL)
        checked = await connector.check(config, CREDENTIAL)

        assert {f.name for f in listing.files} == names
        assert checked == ConnectionCheck(ok=True)
        assert version.startswith("dropbox/1 ") and len(version.split(" ")) == 2
        assert team.paths().count("users/get_current_account") == 1
        assert not any("dropbox-api-path-root" in r.headers for r in team.requests)

    async def test_a_decomposed_name_matches_the_own_folder(self, team: DropboxAccount) -> None:
        team.rename_member_folder("José")

        listing = await _connector(team).list_files({"folders": ["/Jose\u0301"]}, CREDENTIAL)

        assert {f.name for f in listing.files} == _HOME_FILES

    async def test_a_real_folder_named_like_the_own_folder_wins(self, team: DropboxAccount) -> None:
        team.add("lookalike", "Dawid W", parent="root")
        team.add("inside", "Inside.md", parent="lookalike", content=b"x")

        listing = await _connector(team).list_files({"folders": ["/Dawid W"]}, CREDENTIAL)

        assert [f.name for f in listing.files] == ["Inside.md"]
        assert "users/get_current_account" not in team.paths()

    async def test_both_spellings_keep_the_same_documents(self, team: DropboxAccount) -> None:
        short = await _connector(team).list_files({"folders": ["/Handbook"]}, CREDENTIAL)
        real = await _connector(team).list_files({"folders": ["/Dawid W/Handbook"]}, CREDENTIAL)

        assert {f.source_path for f in short.files} == {f.source_path for f in real.files}

    async def test_quiet_cursors_of_a_real_path_need_no_lookup(self, team: DropboxAccount) -> None:
        config = {"folders": ["/Dawid W/Handbook"]}
        version = await _connector(team).remote_version(config, CREDENTIAL, None)
        team.requests.clear()

        again = await _connector(team).remote_version(config, CREDENTIAL, version)

        assert again == version
        assert team.paths("api.dropboxapi.com") == ["oauth2/token", "files/list_folder/continue"]

    async def test_a_change_under_a_real_path_gives_a_fresh_version(
        self, team: DropboxAccount
    ) -> None:
        config = {"folders": ["/Dawid W/Handbook"]}
        version = await _connector(team).remote_version(config, CREDENTIAL, None)
        team.edit("faq", b"Edited.")

        assert await _connector(team).remote_version(config, CREDENTIAL, version) != version

    async def test_a_missing_folder_asks_the_account_once_and_keeps_its_refusal(
        self, team: DropboxAccount
    ) -> None:
        config = {"folders": ["/Nope", "/Dawid W/Nope"]}
        connector = _connector(team)

        with pytest.raises(BadRequestError) as remote:
            await connector.remote_version(config, CREDENTIAL, None)
        with pytest.raises(BadRequestError) as listed:
            await connector.list_files(config, CREDENTIAL)

        assert remote.value.message.startswith("There is no folder /Nope in this Dropbox")
        assert listed.value.message == remote.value.message
        assert team.paths().count("users/get_current_account") == 1

    async def test_a_folder_under_the_own_folder_that_does_not_exist_is_named_as_typed(
        self, team: DropboxAccount
    ) -> None:
        result = await _connector(team).check({"folders": ["/Dawid W/Nope"]}, CREDENTIAL)

        assert result.findings[0].startswith("There is no folder /Dawid W/Nope in this Dropbox")

    @pytest.mark.parametrize("lookup", ["missing_scope", "server_error", "timeout"])
    async def test_a_lookup_that_fails_keeps_the_refusal_and_flags_no_credential(
        self, team: DropboxAccount, sleeps: list[float], lookup: str
    ) -> None:
        if lookup == "missing_scope":
            team.granted_scopes = ("files.metadata.read", "files.content.read")
        else:
            answer = server_error() if lookup == "server_error" else httpx.ReadTimeout("slow")
            team.queue("users/get_current_account", *[answer] * 4)
        config = {"folders": ["/Dawid W/Handbook"]}
        connector = _connector(team)

        with pytest.raises(BadRequestError) as caught:
            await connector.list_files(config, CREDENTIAL)
        checked = await connector.check(config, CREDENTIAL)

        assert not isinstance(caught.value, SourceCredentialRefused)
        assert caught.value.message.startswith("There is no folder /Dawid W/Handbook in this")
        assert checked.findings == [caught.value.message]
        assert team.paths().count("users/get_current_account") <= 4

    async def test_an_account_without_a_separate_team_space_keeps_the_refusal(
        self, account: DropboxAccount
    ) -> None:
        with pytest.raises(BadRequestError, match="There is no folder /Me/Handbook"):
            await _connector(account).list_files({"folders": ["/Me/Handbook"]}, CREDENTIAL)

        assert account.paths().count("users/get_current_account") == 1

    async def test_an_existing_folder_never_asks_for_the_account(
        self, account: DropboxAccount
    ) -> None:
        connector = _connector(account)
        await connector.remote_version(CONFIG, CREDENTIAL, None)
        await connector.list_files(CONFIG, CREDENTIAL)
        await connector.check(CONFIG, CREDENTIAL)

        assert "users/get_current_account" not in account.paths()

    @pytest.mark.parametrize("home_path", [None, "/Members/Dawid W"])
    async def test_an_own_folder_that_is_not_one_name_at_the_top_is_not_stripped(
        self, team: DropboxAccount, home_path: str | None
    ) -> None:
        team.home_path = home_path

        with pytest.raises(BadRequestError, match="There is no folder"):
            await _connector(team).list_files({"folders": ["/Dawid W/Handbook"]}, CREDENTIAL)

    @pytest.mark.parametrize("fixture", ["account", "team"])
    async def test_a_personal_root_resolving_as_typed_asks_nothing_more(
        self, request: pytest.FixtureRequest, fixture: str
    ) -> None:
        dropbox: DropboxAccount = request.getfixturevalue(fixture)
        config = {"folders": ["/"], "space": "personal"}
        connector = _connector(dropbox)

        await connector.remote_version(config, CREDENTIAL, None)
        await connector.list_files(config, CREDENTIAL)
        checked = await connector.check(config, CREDENTIAL)

        assert checked == ConnectionCheck(ok=True)
        assert not any(p.startswith("users/") for p in dropbox.paths())

    @pytest.mark.parametrize("fixture", ["account", "team"])
    async def test_a_missing_personal_root_is_refused_without_asking_for_the_account(
        self, request: pytest.FixtureRequest, fixture: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An App folder app's own folder is missing until something is put in it.

        `/` can never sit under the member's own folder, so it is not a reason to ask.
        """
        dropbox: DropboxAccount = request.getfixturevalue(fixture)
        dropbox.granted_scopes = ("files.metadata.read", "files.content.read")
        dropbox.queue("files/list_folder", conflict("path", "not_found"))

        with caplog.at_level(logging.INFO):
            checked = await _connector(dropbox).check({"folders": ["/"]}, CREDENTIAL)

        assert checked.findings[0].startswith("There is no folder / in this Dropbox")
        assert not any(p.startswith("users/") for p in dropbox.paths())
        assert "account" not in caplog.text

    async def test_a_team_members_real_path_checks_ok_with_one_lookup(
        self, team: DropboxAccount
    ) -> None:
        checked = await _connector(team).check({"folders": ["/Dawid W"]}, CREDENTIAL)

        assert checked == ConnectionCheck(ok=True)
        assert team.paths().count("users/get_current_account") == 1
