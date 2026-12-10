# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx==0.28.1", "pyjwt[crypto]==2.15.1", "pydantic==2.14.4"]
# ///
"""Submit a release's iOS build to App Store review through the App Store Connect API.

The release workflow uploads every stable release to TestFlight. This step turns
that build into an App Store version and submits it, but only when the app
itself changed since the version the store last published, or when forced. The
store reviews one version at a time, so a version still in review is left alone.

Every write is repeatable: a rerun finds the version, build, notes and
submission it already made and continues from there.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import jwt
from pydantic import BaseModel, Field, TypeAdapter

API = "https://api.appstoreconnect.apple.com"
# What reaches the iOS binary: the app and the Rust core it shares with the desktop app.
APP_PATHS = ("mobile", "desktop/core")
DEFAULT_WHATS_NEW = "Bug fixes and improvements."

LIVE = "READY_FOR_DISTRIBUTION"
# A version that was ever on sale; the store refuses release notes on the first one.
RELEASED = frozenset({LIVE, "REPLACED_WITH_NEW_VERSION"})
# READY_FOR_REVIEW is a version in a draft submission nobody has sent yet.
EDITABLE = frozenset(
    {"PREPARE_FOR_SUBMISSION", "READY_FOR_REVIEW", "DEVELOPER_REJECTED", "INVALID_BINARY"}
)
REJECTED = frozenset({"REJECTED", "METADATA_REJECTED"})
IN_FLIGHT = frozenset(
    {
        "WAITING_FOR_REVIEW",
        "IN_REVIEW",
        "WAITING_FOR_EXPORT_COMPLIANCE",
        "ACCEPTED",
        "PENDING_APPLE_RELEASE",
        "PENDING_DEVELOPER_RELEASE",
        "PROCESSING_FOR_DISTRIBUTION",
    }
)
OPEN_SUBMISSIONS = "READY_FOR_REVIEW,UNRESOLVED_ISSUES"

type Json = dict[str, object]
type Sleep = Callable[[float], None]
type Clock = Callable[[], float]


class AppStoreConnectError(Exception):
    """App Store Connect refused a request, or the release cannot be submitted."""


class _VersionAttributes(BaseModel):
    version_string: str = Field(alias="versionString")
    state: str = Field(alias="appVersionState")
    created: datetime = Field(alias="createdDate")


class _VersionResource(BaseModel):
    id: str
    attributes: _VersionAttributes


class _BuildAttributes(BaseModel):
    processing_state: str = Field(alias="processingState")
    uses_non_exempt_encryption: bool | None = Field(alias="usesNonExemptEncryption")


class _BuildResource(BaseModel):
    id: str
    attributes: _BuildAttributes


class _Resource(BaseModel):
    id: str


class _Linkage(BaseModel):
    data: _Resource | None = None


class _ItemAttributes(BaseModel):
    state: str


class _ItemRelationships(BaseModel):
    app_store_version: _Linkage = Field(alias="appStoreVersion", default_factory=_Linkage)


class _ItemResource(BaseModel):
    id: str
    attributes: _ItemAttributes
    relationships: _ItemRelationships


@dataclass(frozen=True)
class Version:
    """An App Store version of the app, newest first when listed."""

    id: str
    version_string: str
    state: str
    created: datetime


@dataclass(frozen=True)
class Skip:
    """Nothing is submitted, for a reason the summary states."""

    reason: str


@dataclass(frozen=True)
class Submit:
    """Submit the release, reusing a version the store still lets us edit."""

    editable: Version | None
    first: bool


@dataclass(frozen=True)
class Credentials:
    """An App Store Connect API key: the role must be App Manager or Admin to submit."""

    key_id: str
    issuer_id: str
    private_key: str

    def token(self, now: float) -> str:
        """Sign a short-lived ES256 token; Apple refuses one valid for over 20 minutes."""
        issued = int(now)
        claims = {
            "iss": self.issuer_id,
            "iat": issued,
            "exp": issued + 15 * 60,
            "aud": "appstoreconnect-v1",
        }
        return jwt.encode(claims, self.private_key, algorithm="ES256", headers={"kid": self.key_id})


class AppStoreConnect:
    """JSON:API transport: signs each request and turns Apple's errors into one exception."""

    def __init__(
        self,
        credentials: Credentials,
        client: httpx.Client,
        clock: Clock = time.time,
        sleep: Sleep = time.sleep,
    ) -> None:
        self._credentials = credentials
        self._client = client
        self._clock = clock
        self._sleep = sleep

    def get(self, path: str, params: Mapping[str, str] | None = None) -> Json:
        """Read, retrying a throttled or failed read; a read has no effect to repeat."""
        for attempt in range(1, 4):
            try:
                response = self._send("GET", path, params=params)
            except httpx.TransportError:
                if attempt == 3:
                    raise
            else:
                transient = response.status_code == 429 or response.status_code >= 500
                if not transient or attempt == 3:
                    return self._body("GET", path, response)
            self._sleep(5.0 * attempt)
        raise AssertionError("unreachable")

    def post(self, path: str, data: Json) -> Json:
        """Create a resource. Not retried: a lost reply may still have created it."""
        return self._body("POST", path, self._send("POST", path, json={"data": data}))

    def patch(self, path: str, data: Json) -> None:
        """Change a resource or a relationship; Apple answers a relationship with no body."""
        self._body("PATCH", path, self._send("PATCH", path, json={"data": data}))

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Json | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._credentials.token(self._clock())}"}
        return self._client.request(method, API + path, params=params, json=json, headers=headers)

    @staticmethod
    def _body(method: str, path: str, response: httpx.Response) -> Json:
        if response.is_error:
            raise AppStoreConnectError(
                f"{method} {path} returned {response.status_code}: {_apple_errors(response)}"
            )
        if not response.content:
            return {}
        body: Json = response.json()
        return body


def _apple_errors(response: httpx.Response) -> str:
    """Apple's own error codes and details; they name the refusal, never the key."""
    try:
        errors = response.json().get("errors", [])
    except (json.JSONDecodeError, AttributeError):
        return response.reason_phrase
    return "; ".join(f"{error.get('code')}: {error.get('detail')}" for error in errors) or (
        response.reason_phrase
    )


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def decide(
    versions: list[Version],
    target: str,
    *,
    force: bool,
    app_changed_since: Callable[[str], bool],
) -> Skip | Submit:
    """Choose whether this release goes to review, from the store's versions newest first."""
    for version in versions:
        if version.state in IN_FLIGHT:
            return Skip(
                f"{version.version_string} is {version.state}; the store reviews one version "
                "at a time, so this release stays in TestFlight"
            )
    rejected = next((v for v in versions if v.state in REJECTED), None)
    if rejected is not None and not force:
        return Skip(
            f"{rejected.version_string} was rejected ({rejected.state}); answer App Review, "
            "then run the workflow again with the App Store option"
        )
    live = next((v for v in versions if v.state == LIVE), None)
    if live is not None:
        if _parts(target) <= _parts(live.version_string):
            return Skip(f"{live.version_string} is already on the App Store")
        if not force and not app_changed_since(live.version_string):
            return Skip(f"the app has not changed since {live.version_string}, on the App Store")
    editable = next((v for v in versions if v.state in EDITABLE | REJECTED), None)
    return Submit(editable, first=not any(v.state in RELEASED for v in versions))


def find_app(api: AppStoreConnect, bundle_id: str) -> str:
    """The App Store Connect app registered for the bundle identifier."""
    apps = TypeAdapter(list[_Resource]).validate_python(
        api.get("/v1/apps", {"filter[bundleId]": bundle_id})["data"]
    )
    if not apps:
        raise AppStoreConnectError(f"No App Store Connect app has bundle ID {bundle_id}")
    return apps[0].id


def list_versions(api: AppStoreConnect, app_id: str) -> list[Version]:
    """The app's iOS versions, newest first."""
    body = api.get(
        f"/v1/apps/{app_id}/appStoreVersions", {"filter[platform]": "IOS", "limit": "200"}
    )
    resources = TypeAdapter(list[_VersionResource]).validate_python(body["data"])
    versions = [
        Version(r.id, r.attributes.version_string, r.attributes.state, r.attributes.created)
        for r in resources
    ]
    return sorted(versions, key=lambda v: v.created, reverse=True)


def wait_for_build(
    api: AppStoreConnect,
    app_id: str,
    version: str,
    build_number: str,
    *,
    timeout: float,
    clock: Clock,
    sleep: Sleep,
) -> str:
    """Wait until Apple has processed the uploaded build, and return its ID."""
    params = {
        "filter[app]": app_id,
        "filter[version]": build_number,
        "filter[preReleaseVersion.version]": version,
        "filter[preReleaseVersion.platform]": "IOS",
        "limit": "1",
    }
    deadline = clock() + timeout
    while True:
        builds = TypeAdapter(list[_BuildResource]).validate_python(
            api.get("/v1/builds", params)["data"]
        )
        build = builds[0] if builds else None
        if build is not None and build.attributes.processing_state in {"FAILED", "INVALID"}:
            raise AppStoreConnectError(
                f"Build {version} ({build_number}) is {build.attributes.processing_state}"
            )
        if build is not None and build.attributes.processing_state == "VALID":
            if build.attributes.uses_non_exempt_encryption is None:
                raise AppStoreConnectError(
                    f"Build {version} ({build_number}) has no export compliance answer; set "
                    "ITSAppUsesNonExemptEncryption in the app's Info.plist"
                )
            return build.id
        if clock() >= deadline:
            raise AppStoreConnectError(
                f"Build {version} ({build_number}) was not processed within {timeout / 60:.0f} minutes"
            )
        sleep(60.0)


def prepare_version(
    api: AppStoreConnect, app_id: str, editable: Version | None, version: str
) -> str:
    """Create the App Store version, or renumber the one still being prepared."""
    attributes: Json = {"versionString": version, "releaseType": "AFTER_APPROVAL"}
    if editable is not None:
        api.patch(
            f"/v1/appStoreVersions/{editable.id}",
            {"type": "appStoreVersions", "id": editable.id, "attributes": attributes},
        )
        return editable.id
    created = api.post(
        "/v1/appStoreVersions",
        {
            "type": "appStoreVersions",
            "attributes": {**attributes, "platform": "IOS"},
            "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
        },
    )
    return _Resource.model_validate(created["data"]).id


def set_whats_new(api: AppStoreConnect, version_id: str, text: str) -> None:
    """Write the release notes in every language the listing has."""
    body = api.get(f"/v1/appStoreVersions/{version_id}/appStoreVersionLocalizations")
    for localization in TypeAdapter(list[_Resource]).validate_python(body["data"]):
        api.patch(
            f"/v1/appStoreVersionLocalizations/{localization.id}",
            {
                "type": "appStoreVersionLocalizations",
                "id": localization.id,
                "attributes": {"whatsNew": text},
            },
        )


def submit_for_review(api: AppStoreConnect, app_id: str, version_id: str) -> None:
    """Add the version to the app's open review submission, or a new one, and submit it."""
    open_submissions = TypeAdapter(list[_Resource]).validate_python(
        api.get(
            "/v1/reviewSubmissions",
            {"filter[app]": app_id, "filter[platform]": "IOS", "filter[state]": OPEN_SUBMISSIONS},
        )["data"]
    )
    if open_submissions:
        submission_id = open_submissions[0].id
        items = TypeAdapter(list[_ItemResource]).validate_python(
            api.get(f"/v1/reviewSubmissions/{submission_id}/items", {"include": "appStoreVersion"})[
                "data"
            ]
        )
        item = next(
            (
                item
                for item in items
                if item.relationships.app_store_version.data is not None
                and item.relationships.app_store_version.data.id == version_id
            ),
            None,
        )
        # App Review answers a rejected item, so the corrected one is marked resolved
        # before the submission goes back.
        if item is not None and item.attributes.state == "REJECTED":
            api.patch(
                f"/v1/reviewSubmissionItems/{item.id}",
                {"type": "reviewSubmissionItems", "id": item.id, "attributes": {"resolved": True}},
            )
        included = item is not None
    else:
        created = api.post(
            "/v1/reviewSubmissions",
            {
                "type": "reviewSubmissions",
                "attributes": {"platform": "IOS"},
                "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
            },
        )
        submission_id = _Resource.model_validate(created["data"]).id
        included = False
    if not included:
        api.post(
            "/v1/reviewSubmissionItems",
            {
                "type": "reviewSubmissionItems",
                "relationships": {
                    "reviewSubmission": {
                        "data": {"type": "reviewSubmissions", "id": submission_id}
                    },
                    "appStoreVersion": {"data": {"type": "appStoreVersions", "id": version_id}},
                },
            },
        )
    api.patch(
        f"/v1/reviewSubmissions/{submission_id}",
        {"type": "reviewSubmissions", "id": submission_id, "attributes": {"submitted": True}},
    )


@dataclass(frozen=True)
class Release:
    """The release to submit: its version, its TestFlight build and its notes."""

    bundle_id: str
    version: str
    build_number: str
    whats_new: str
    force: bool


def run(
    api: AppStoreConnect,
    release: Release,
    *,
    app_changed_since: Callable[[str], bool],
    build_timeout: float = 60 * 60,
    clock: Clock = time.time,
    sleep: Sleep = time.sleep,
) -> str:
    """Submit the release when it should go to review; return the summary line."""
    app_id = find_app(api, release.bundle_id)
    decision = decide(
        list_versions(api, app_id),
        release.version,
        force=release.force,
        app_changed_since=app_changed_since,
    )
    if isinstance(decision, Skip):
        return f"App Store: {release.version} not submitted - {decision.reason}."
    build_id = wait_for_build(
        api,
        app_id,
        release.version,
        release.build_number,
        timeout=build_timeout,
        clock=clock,
        sleep=sleep,
    )
    version_id = prepare_version(api, app_id, decision.editable, release.version)
    api.patch(
        f"/v1/appStoreVersions/{version_id}/relationships/build",
        {"type": "builds", "id": build_id},
    )
    if not decision.first:
        set_whats_new(api, version_id, release.whats_new)
    submit_for_review(api, app_id, version_id)
    return (
        f"App Store: {release.version} ({release.build_number}) submitted for review; "
        "it goes live when Apple approves it."
    )


def app_changed_since(root: Path, commit: str, version: str) -> bool:
    """Whether the app's sources differ between a store version's tag and this commit."""
    tag = f"v{version}"
    known = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if known.returncode != 0:
        return True
    diff = subprocess.run(
        ["git", "diff", "--quiet", tag, commit, "--", *APP_PATHS], cwd=root, check=False
    )
    if diff.returncode not in {0, 1}:
        raise AppStoreConnectError(f"git diff {tag} {commit} failed")
    return diff.returncode == 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="the release tag, v1.MINOR.PATCH")
    parser.add_argument("--commit", required=True, help="the commit the tag names")
    parser.add_argument("--build-number", required=True, help="the TestFlight build number")
    parser.add_argument("--whats-new", default="", help="release notes for the store")
    parser.add_argument(
        "--force", action="store_true", help="submit without an app change or after a rejection"
    )
    args = parser.parse_args(argv)
    if not args.tag.startswith("v1."):
        raise SystemExit("App Store releases use a stable v1.MINOR.PATCH tag")
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "mobile/src-tauri/tauri.conf.json").read_text())
    release = Release(
        bundle_id=config["identifier"],
        version=args.tag[1:],
        build_number=args.build_number,
        whats_new=args.whats_new.strip() or DEFAULT_WHATS_NEW,
        force=args.force,
    )
    credentials = Credentials(
        key_id=os.environ["APP_STORE_CONNECT_KEY_ID"],
        issuer_id=os.environ["APP_STORE_CONNECT_ISSUER_ID"],
        private_key=os.environ["APP_STORE_CONNECT_KEY_P8"],
    )
    with httpx.Client(timeout=httpx.Timeout(30.0)) as client:
        try:
            summary = run(
                AppStoreConnect(credentials, client),
                release,
                app_changed_since=lambda version: app_changed_since(root, args.commit, version),
            )
        except AppStoreConnectError as error:
            print(f"::error::App Store submission failed: {error}")
            return 1
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
