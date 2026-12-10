"""App Store submission decides like a release manager and repeats safely."""

import importlib.util
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "app_store_submit", ROOT / "scripts/app_store_submit.py"
)
assert spec is not None and spec.loader is not None
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
RELEASE = store.Release(
    bundle_id="co.vstorm.agenticos",
    version="1.120.0",
    build_number="190",
    whats_new="Faster chats.",
    force=False,
)


def version(version_id: str, number: str, state: str, day: int) -> dict[str, object]:
    return {
        "id": version_id,
        "attributes": {
            "versionString": number,
            "appVersionState": state,
            "createdDate": f"2026-12-{day:02d}T10:00:00Z",
        },
    }


def attributes(body: object) -> object:
    assert isinstance(body, dict)
    return body["attributes"]


class FakeStore:
    """The few App Store Connect resources a submission touches, kept in memory."""

    def __init__(
        self,
        versions: list[dict[str, object]],
        builds: list[list[dict[str, object]]] | None = None,
        submissions: list[dict[str, object]] | None = None,
        items: list[dict[str, object]] | None = None,
    ) -> None:
        self.versions = versions
        self.builds = builds or [[self.build("VALID", encryption=False)]]
        self.submissions = submissions or []
        self.items = items or []
        self.writes: list[tuple[str, str, object]] = []
        self.tokens: list[str] = []

    @staticmethod
    def build(state: str, *, encryption: bool | None) -> dict[str, object]:
        return {
            "id": "build-190",
            "attributes": {"processingState": state, "usesNonExemptEncryption": encryption},
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.tokens.append(request.headers["Authorization"].removeprefix("Bearer "))
        path = request.url.path
        if request.method != "GET":
            body = json.loads(request.content)["data"]
            self.writes.append((request.method, path, body))
            if path == "/v1/appStoreVersions":
                return httpx.Response(201, json={"data": {"id": "version-new"}})
            if path == "/v1/reviewSubmissions":
                return httpx.Response(201, json={"data": {"id": "submission-new"}})
            if path.endswith("/relationships/build"):
                return httpx.Response(204)
            return httpx.Response(200, json={"data": body})
        if path == "/v1/apps":
            assert request.url.params["filter[bundleId]"] == "co.vstorm.agenticos"
            return httpx.Response(200, json={"data": [{"id": "app-1"}]})
        if path == "/v1/apps/app-1/appStoreVersions":
            return httpx.Response(200, json={"data": self.versions})
        if path == "/v1/builds":
            assert request.url.params["filter[version]"] == "190"
            assert request.url.params["filter[preReleaseVersion.version]"] == "1.120.0"
            page = self.builds.pop(0) if len(self.builds) > 1 else self.builds[0]
            return httpx.Response(200, json={"data": page})
        if path.endswith("/appStoreVersionLocalizations"):
            return httpx.Response(200, json={"data": [{"id": "loc-en"}, {"id": "loc-pl"}]})
        if path == "/v1/reviewSubmissions":
            return httpx.Response(200, json={"data": self.submissions})
        if path.endswith("/items"):
            return httpx.Response(200, json={"data": self.items})
        raise AssertionError(f"unexpected {request.method} {path}")


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def submit(
    fake: FakeStore,
    release: object = RELEASE,
    *,
    changed: bool = True,
    timeout: float = 3600,
) -> str:
    clock = Clock()
    client = httpx.Client(transport=httpx.MockTransport(fake.handle))
    credentials = store.Credentials(key_id="KEY123", issuer_id="issuer-1", private_key=PEM)
    api = store.AppStoreConnect(credentials, client, clock=clock, sleep=clock.sleep)
    return store.run(
        api,
        release,
        app_changed_since=lambda _: changed,
        build_timeout=timeout,
        clock=clock,
        sleep=clock.sleep,
    )


def test_a_new_version_is_created_attached_described_and_submitted() -> None:
    fake = FakeStore([version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9)])

    summary = submit(fake)

    assert summary.startswith("App Store: 1.120.0 (190) submitted for review")
    assert [(method, path) for method, path, _ in fake.writes] == [
        ("POST", "/v1/appStoreVersions"),
        ("PATCH", "/v1/appStoreVersions/version-new/relationships/build"),
        ("PATCH", "/v1/appStoreVersionLocalizations/loc-en"),
        ("PATCH", "/v1/appStoreVersionLocalizations/loc-pl"),
        ("POST", "/v1/reviewSubmissions"),
        ("POST", "/v1/reviewSubmissionItems"),
        ("PATCH", "/v1/reviewSubmissions/submission-new"),
    ]
    created = fake.writes[0][2]
    assert attributes(created) == {
        "versionString": "1.120.0",
        "releaseType": "AFTER_APPROVAL",
        "platform": "IOS",
    }
    assert fake.writes[1][2] == {"type": "builds", "id": "build-190"}
    assert attributes(fake.writes[2][2]) == {"whatsNew": "Faster chats."}
    assert attributes(fake.writes[6][2]) == {"submitted": True}


def test_each_request_carries_a_short_lived_es256_token() -> None:
    fake = FakeStore([version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9)])
    submit(fake)

    token = fake.tokens[0]
    assert jwt.get_unverified_header(token)["kid"] == "KEY123"
    claims = jwt.decode(
        token,
        KEY.public_key(),
        algorithms=["ES256"],
        audience="appstoreconnect-v1",
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "issuer-1"
    assert 0 < claims["exp"] - claims["iat"] <= 20 * 60


@pytest.mark.parametrize("state", ["WAITING_FOR_REVIEW", "IN_REVIEW", "PENDING_DEVELOPER_RELEASE"])
def test_a_version_in_review_holds_back_the_next_release(state: str) -> None:
    fake = FakeStore([version("v-review", "1.118.1", state, 9)])

    summary = submit(fake)

    assert "1.118.1 is " + state in summary
    assert fake.writes == []


def test_an_unchanged_app_stays_in_testflight_unless_forced() -> None:
    fake = FakeStore([version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9)])
    assert "has not changed since 1.118.1" in submit(fake, changed=False)
    assert fake.writes == []

    forced = store.Release(**{**RELEASE.__dict__, "force": True})
    assert "submitted for review" in submit(fake, forced, changed=False)


def test_a_release_no_newer_than_the_store_is_skipped_even_when_forced() -> None:
    fake = FakeStore([version("v-live", "1.120.0", "READY_FOR_DISTRIBUTION", 9)])
    forced = store.Release(**{**RELEASE.__dict__, "force": True})

    assert "1.120.0 is already on the App Store" in submit(fake, forced)
    assert fake.writes == []


def test_a_rejection_waits_for_a_person_then_reuses_the_rejected_version() -> None:
    versions = [
        version("v-rejected", "1.119.0", "REJECTED", 10),
        version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9),
    ]
    fake = FakeStore(versions)
    assert "1.119.0 was rejected" in submit(fake)
    assert fake.writes == []

    forced = store.Release(**{**RELEASE.__dict__, "force": True})
    submit(fake, forced)
    method, path, body = fake.writes[0]
    assert (method, path) == ("PATCH", "/v1/appStoreVersions/v-rejected")
    assert attributes(body) == {"versionString": "1.120.0", "releaseType": "AFTER_APPROVAL"}


def test_a_rerun_reuses_the_prepared_version_and_its_open_submission() -> None:
    fake = FakeStore(
        [
            version("v-draft", "1.120.0", "PREPARE_FOR_SUBMISSION", 10),
            version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9),
        ],
        submissions=[{"id": "submission-open"}],
        items=[
            {
                "id": "item-1",
                "attributes": {"state": "READY_FOR_REVIEW"},
                "relationships": {"appStoreVersion": {"data": {"id": "v-draft"}}},
            }
        ],
    )

    submit(fake)

    assert [(method, path) for method, path, _ in fake.writes] == [
        ("PATCH", "/v1/appStoreVersions/v-draft"),
        ("PATCH", "/v1/appStoreVersions/v-draft/relationships/build"),
        ("PATCH", "/v1/appStoreVersionLocalizations/loc-en"),
        ("PATCH", "/v1/appStoreVersionLocalizations/loc-pl"),
        ("PATCH", "/v1/reviewSubmissions/submission-open"),
    ]


def test_the_first_store_version_needs_no_baseline_and_takes_no_release_notes() -> None:
    fake = FakeStore([])

    assert "submitted for review" in submit(fake, changed=False)
    assert not any("Localizations" in path for _, path, _ in fake.writes)


def test_a_draft_submission_left_by_a_failed_run_is_sent() -> None:
    fake = FakeStore(
        [
            version("v-draft", "1.120.0", "READY_FOR_REVIEW", 10),
            version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9),
        ],
        submissions=[{"id": "submission-open"}],
        items=[
            {
                "id": "item-1",
                "attributes": {"state": "READY_FOR_REVIEW"},
                "relationships": {"appStoreVersion": {"data": {"id": "v-draft"}}},
            }
        ],
    )

    assert "submitted for review" in submit(fake)
    assert fake.writes[-1][1] == "/v1/reviewSubmissions/submission-open"


def test_a_forced_resubmission_resolves_the_rejected_item_first() -> None:
    fake = FakeStore(
        [
            version("v-rejected", "1.119.0", "REJECTED", 10),
            version("v-live", "1.118.1", "READY_FOR_DISTRIBUTION", 9),
        ],
        submissions=[{"id": "submission-unresolved"}],
        items=[
            {
                "id": "item-rejected",
                "attributes": {"state": "REJECTED"},
                "relationships": {"appStoreVersion": {"data": {"id": "v-rejected"}}},
            }
        ],
    )
    forced = store.Release(**{**RELEASE.__dict__, "force": True})

    submit(fake, forced)

    assert [(method, path) for method, path, _ in fake.writes][-2:] == [
        ("PATCH", "/v1/reviewSubmissionItems/item-rejected"),
        ("PATCH", "/v1/reviewSubmissions/submission-unresolved"),
    ]
    assert attributes(fake.writes[-2][2]) == {"resolved": True}


def test_submission_waits_for_apple_to_process_the_build() -> None:
    fake = FakeStore(
        [],
        builds=[
            [],
            [FakeStore.build("PROCESSING", encryption=None)],
            [FakeStore.build("VALID", encryption=False)],
        ],
    )

    assert "submitted for review" in submit(fake)


@pytest.mark.parametrize(
    ("builds", "message"),
    [
        ([[FakeStore.build("INVALID", encryption=None)]], "is INVALID"),
        ([[FakeStore.build("VALID", encryption=None)]], "no export compliance answer"),
        ([[FakeStore.build("PROCESSING", encryption=None)]], "not processed within 2 minutes"),
    ],
)
def test_a_build_that_cannot_be_submitted_stops_before_any_write(
    builds: list[list[dict[str, object]]], message: str
) -> None:
    fake = FakeStore([], builds=builds)

    with pytest.raises(store.AppStoreConnectError, match=message):
        submit(fake, timeout=120)
    assert fake.writes == []


def test_apple_errors_name_the_refusal_without_the_key() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"errors": [{"code": "FORBIDDEN_ERROR", "detail": "The API key lacks a role."}]},
        )

    clock = Clock()
    credentials = store.Credentials(key_id="KEY123", issuer_id="issuer-1", private_key=PEM)
    api = store.AppStoreConnect(
        credentials,
        httpx.Client(transport=httpx.MockTransport(refuse)),
        clock=clock,
        sleep=clock.sleep,
    )

    with pytest.raises(store.AppStoreConnectError) as raised:
        api.post("/v1/appStoreVersions", {"type": "appStoreVersions"})
    assert "403: FORBIDDEN_ERROR: The API key lacks a role." in str(raised.value)
    assert "PRIVATE KEY" not in str(raised.value)


def test_reads_retry_a_throttled_reply_and_writes_do_not() -> None:
    replies = [httpx.Response(429), httpx.Response(503), httpx.Response(200, json={"data": []})]
    calls: list[str] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return replies.pop(0) if request.method == "GET" else httpx.Response(500)

    clock = Clock()
    credentials = store.Credentials(key_id="KEY123", issuer_id="issuer-1", private_key=PEM)
    api = store.AppStoreConnect(
        credentials,
        httpx.Client(transport=httpx.MockTransport(flaky)),
        clock=clock,
        sleep=clock.sleep,
    )

    assert api.get("/v1/apps") == {"data": []}
    assert clock.sleeps == [5.0, 10.0]
    with pytest.raises(store.AppStoreConnectError, match="500"):
        api.post("/v1/appStoreVersions", {"type": "appStoreVersions"})
    assert calls == ["GET", "GET", "GET", "POST"]


# Resolved rather than named: a partial path in a subprocess call is ruff S607.
GIT = shutil.which("git") or "/usr/bin/git"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        [GIT, *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_only_app_sources_count_as_an_app_change(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    for relative in ("mobile/ui/index.html", "desktop/core/lib.rs", "backend/app.py"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text("one")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "one")
    git(tmp_path, "tag", "v1.118.1")

    (tmp_path / "backend/app.py").write_text("two")
    git(tmp_path, "commit", "-qam", "backend")
    assert not store.app_changed_since(tmp_path, git(tmp_path, "rev-parse", "HEAD"), "1.118.1")

    (tmp_path / "desktop/core/lib.rs").write_text("two")
    git(tmp_path, "commit", "-qam", "core")
    assert store.app_changed_since(tmp_path, git(tmp_path, "rev-parse", "HEAD"), "1.118.1")
    assert store.app_changed_since(tmp_path, "HEAD", "1.0.0")


def test_versions_are_listed_newest_first() -> None:
    fake = FakeStore(
        [
            version("old", "1.106.0", "REPLACED_WITH_NEW_VERSION", 4),
            version("new", "1.118.1", "READY_FOR_DISTRIBUTION", 9),
        ]
    )
    client = httpx.Client(transport=httpx.MockTransport(fake.handle))
    credentials = store.Credentials(key_id="KEY123", issuer_id="issuer-1", private_key=PEM)
    versions = store.list_versions(store.AppStoreConnect(credentials, client), "app-1")

    assert [v.id for v in versions] == ["new", "old"]
    assert versions[0].created == datetime(2026, 12, 9, 10, tzinfo=UTC)
