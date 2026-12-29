"""Author-selected endpoints and the file operations supplied by the current run."""

from collections.abc import Mapping
from typing import BinaryIO, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


async def describe_upload(
    _deps: object, _args: Mapping[str, object], config: BaseModel | None
) -> dict[str, str] | None:
    """Show the configured endpoint on the approval card without query parameters."""
    if isinstance(config, HttpFilesConfig) and config.upload_url:
        return {"destination": config.upload_url.partition("?")[0]}
    return None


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
