"""Author-selected endpoints and the file operations supplied by the current run."""

import unicodedata
from collections.abc import Iterable, Mapping
from typing import BinaryIO, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_ai_backends.permissions import PermissionChecker

from app.agents.capabilities.sandbox._permissions import workspace_ruleset
from app.services.workspace_upload import WorkspaceChunk


class HttpFilesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    download_folder: str = Field(
        default="",
        max_length=2048,
        title="Download folder",
        description="HTTPS folder URL ending in a slash. Only files in this folder can be requested.",
    )
    upload_url: str = Field(
        default="",
        max_length=2048,
        title="Upload URL",
        description="Fixed HTTPS endpoint accepting a multipart file. Leave blank to disable uploads.",
    )
    scheme: Literal["Bearer", "token"] = Field(
        default="Bearer",
        title="Authorization scheme",
        description="Prefix for the token stored in the HTTP credential.",
    )

    @field_validator("download_folder", "upload_url")
    @classmethod
    def _https(cls, value: str) -> str:
        url = urlsplit(value)
        if value and (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.fragment
            or "\\" in value
            or url.port == 0
            or any(c.isspace() or not c.isprintable() for c in value)
        ):
            raise ValueError("Use an HTTPS address without a login or fragment.")
        return value

    @field_validator("download_folder")
    @classmethod
    def _folder(cls, value: str) -> str:
        if value and (not value.endswith("/") or "?" in value):
            raise ValueError("End the download folder with a slash and omit query parameters.")
        return value


_NAME_COLUMNS = 20
"""How much of a file name the approval sentence quotes: with more, a phone's two lines
end before the address that follows the name."""


def allowed_name(name: str) -> bool:
    """Whether the tools take `name`: one plain file the workspace lets an agent read."""
    return (
        bool(name)
        and name == name.rstrip()
        and len(name.encode()) <= 200
        and not name.startswith(".")
        and not any(c in name for c in "/\\%?#")
        and name.isprintable()
        and PermissionChecker(workspace_ruleset()).check_sync("read", "/" + name) == "allow"
    )


def _leading(chars: Iterable[str], columns: int) -> str:
    """The first of `chars` that fit in `columns`. An East Asian wide one takes two."""
    kept = ""
    for char in chars:
        columns -= 2 if unicodedata.east_asian_width(char) in "WF" else 1
        if columns < 0:
            break
        kept += char
    return kept


def _short_name(name: str) -> str:
    """`name`, or its start and its end where it is long: the end says what kind of file it is."""
    if _leading(name, _NAME_COLUMNS) == name:
        return name
    half = _NAME_COLUMNS // 2
    return f"{_leading(name, half)}…{_leading(reversed(name), half)[::-1]}"


async def describe_upload(
    _deps: object, args: Mapping[str, object], config: BaseModel | None
) -> dict[str, str] | None:
    """Which file goes to which address, for the approval: the address without its query.

    A name the tool refuses is left out, so no sentence is built around it.
    """
    if not isinstance(config, HttpFilesConfig) or not config.upload_url:
        return None
    described = {"destination": config.upload_url.partition("?")[0]}
    name = args.get("filename")
    if isinstance(name, str) and allowed_name(name):
        described["file"] = _short_name(name)
    return described


@runtime_checkable
class ProjectFiles(Protocol):
    @property
    def project_id(self) -> UUID | None: ...

    async def save_http_chunk(self, project_id: UUID, chunk: WorkspaceChunk | None) -> None: ...

    async def http_output(self, project_id: UUID, name: str, target: BinaryIO) -> str: ...


class Download(BaseModel):
    """One filename from an authorised listing, with optional exact lookup parameters."""

    model_config = ConfigDict(extra="forbid")
    filename: str
    query: dict[str, str] | None = None
    expected_sha256: str | None = None
