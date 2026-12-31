"""Owned, credential-free payloads carried by resource definitions."""

from collections.abc import Mapping
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.agents.model_resolver import ModelApi, ModelRegion
from app.core.skill_files import (
    ResourceEncoding,
    decode_skill_file,
    encode_skill_file,
    validate_skill_metadata,
)
from app.schemas.context import ContextModeLiteral
from app.schemas.document_group import EditionLabel, GroupName
from app.schemas.mcp_app import McpAppDomain
from app.schemas.model_profile import MemberAssertion
from app.schemas.skill import SkillResourceUpdate, SkillUpdate
from app.services.ingestion_config import IngestionConfig as PortableIngestionConfig


def portable_connection_settings(
    url: str | None, params: Mapping[str, JsonValue] | None = None
) -> bool:
    """Opaque URL parameters and transport headers can carry credentials.

    Their meaning is server-specific. Do not guess which query/header values are
    safe, or strip them and pretend the resulting connection is equivalent.
    Such resources travel as references and need destination configuration.
    """
    try:
        endpoint = urlsplit(url or "")
    except ValueError:
        return False
    return (
        endpoint.username is None
        and endpoint.password is None
        and not endpoint.query
        and not endpoint.fragment
        and not (params and params.get("extra_headers"))
    )


class ProjectContent(BaseModel):
    """Only member-visible links. No grants, chat history or live workspace identity."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    instructions: str = Field(default="", max_length=20_000)
    default_agent_id: UUID | None = Field(default=None, json_schema_extra={"x-resource": "agent"})
    sandbox_connection_id: UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        json_schema_extra={"x-resource": "sandbox_connection"},
    )
    source_runtime: str | None = Field(
        default=None, max_length=64, exclude_if=lambda value: value is None
    )
    main_workflow_id: UUID | None = Field(
        default=None, json_schema_extra={"x-resource": "workflow"}
    )
    agents: tuple[UUID, ...] = Field(
        default=(), max_length=500, json_schema_extra={"x-resource": "agent"}
    )
    workflows: tuple[UUID, ...] = Field(
        default=(), max_length=500, json_schema_extra={"x-resource": "workflow"}
    )
    apps: tuple[UUID, ...] = Field(
        default=(), max_length=500, json_schema_extra={"x-resource": "app"}
    )
    tables: tuple[UUID, ...] = Field(
        default=(), max_length=500, json_schema_extra={"x-resource": "table"}
    )

    @model_validator(mode="after")
    def linked_workflow(self) -> Self:
        if self.main_workflow_id and self.main_workflow_id not in self.workflows:
            raise ValueError("The main workflow must be linked to the project")
        return self


class ContextContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=500)
    content: str
    format: str = Field(default="md", min_length=1, max_length=16)
    mode: ContextModeLiteral = "inject"


class SkillFileContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    content: str
    encoding: ResourceEncoding = Field(default="utf8", exclude_if=lambda value: value == "utf8")

    @model_validator(mode="after")
    def canonical_body(self) -> Self:
        body = encode_skill_file(decode_skill_file(self.content, self.encoding))
        self.content, self.encoding = body.content, body.encoding
        return self


class SkillContent(BaseModel):
    manifest_metadata: dict[str, JsonValue] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )

    @field_validator("manifest_metadata", mode="before")
    @classmethod
    def valid_manifest_metadata(cls, value: object) -> dict[str, JsonValue]:
        return validate_skill_metadata(value)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=64)
    description: str
    content: str
    category: str | None = Field(default=None, max_length=64)
    files: tuple[SkillFileContent, ...] = Field(default=(), max_length=10_000)


class SkillSnapshotContent(SkillContent):
    skill_id: UUID = Field(json_schema_extra={"x-resource": "skill"})
    number: int = Field(ge=1)


class PortableMemberAssertion(MemberAssertion):
    """A profile's member assertion, its signing key carried as a vault reference.

    The key itself never travels. The importer maps `secret_id` to a destination
    key, and creation checks that key as it checks the provider's: a member
    assertion key the importer can see, stored for the profile's endpoint.
    """

    model_config = ConfigDict(extra="forbid")

    secret_id: UUID = Field(json_schema_extra={"x-resource": "secret"})


class ModelContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, allow_inf_nan=False)

    label: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=255)
    secret_id: UUID | None = Field(default=None, json_schema_extra={"x-resource": "secret"})
    base_url: str | None = Field(default=None, max_length=512)
    api: ModelApi | None = None
    region: ModelRegion | None = None
    params: dict[str, JsonValue] = Field(default_factory=dict)
    fallback_profile_ids: list[UUID] = Field(
        default_factory=list, json_schema_extra={"x-resource": "model_profile"}
    )
    # Dropping it would leave a copy that sends its gateway no member at all,
    # so it travels whenever the profile does, and skipping its key refuses
    # the copy rather than disabling the assertion.
    member_assertion: PortableMemberAssertion | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def connection_fields(self) -> Self:
        if not portable_connection_settings(self.base_url, self.params):
            raise ValueError(
                "Configure connection URLs and transport headers at the destination; do not put them in a portable model definition"
            )
        return self


class McpContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=32)
    label: str | None = Field(default=None, max_length=64)
    url: str = Field(min_length=1, max_length=2048)
    allowed_tools: list[str] | None = None
    include_instructions: bool = False
    trust_read_only_hints: bool = False
    mcp_apps: bool = False
    mcp_app_domains: list[McpAppDomain] = Field(default_factory=list, max_length=32)
    catalog_key: str | None = None

    @field_validator("url")
    @classmethod
    def connection_url(cls, value: str) -> str:
        if not portable_connection_settings(value):
            raise ValueError(
                "Configure URL parameters at the destination; do not put them in a portable MCP definition"
            )
        return value


class ImportedSkillUpdate(SkillUpdate):
    """An existing snapshot's exact text must survive the usual form normalization."""

    model_config = ConfigDict(str_strip_whitespace=False)


class ImportedSkillResourceUpdate(SkillResourceUpdate):
    model_config = ConfigDict(str_strip_whitespace=False)


class PortableEdition(BaseModel):
    """Which document of the base a file is an edition of, or that it is one of nothing."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    document: GroupName | None = None
    label: EditionLabel | None = None
    position: int | None = Field(default=None, ge=1)
    decided_by: Literal["person", "pattern"] = "person"
    is_duplicate: bool = False

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.document is not None and not (self.label and self.position):
            raise ValueError("An edition of a document needs a label and a position")
        return self


class KnowledgeDocumentContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    # A logical asset name, deliberately not a resource binding or storage path.
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    filename: str = Field(min_length=1, max_length=255)
    filesize: int = Field(ge=0, le=2 * 1024**3)
    filetype: str = Field(min_length=1, max_length=20)
    ingestion_config: PortableIngestionConfig = Field(default_factory=PortableIngestionConfig)
    organizational_unit: str | None = Field(default=None, max_length=255)
    # Left out when nobody decided about the file: a deployment from before
    # editions refuses a field it does not know.
    edition: PortableEdition | None = Field(default=None, exclude_if=lambda value: value is None)


class KnowledgeBaseContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    ingestion_config: PortableIngestionConfig = Field(default_factory=PortableIngestionConfig)
    embedding_model: str = Field(min_length=1, max_length=128)
    embedding_provider: str = Field(min_length=1, max_length=32)
    embedding_dim: int = Field(ge=1, le=65536)
    embedding_secret_id: UUID | None = Field(
        default=None, json_schema_extra={"x-resource": "secret"}
    )
    embedding_endpoint_id: UUID | None = Field(
        default=None, json_schema_extra={"x-resource": "local_service"}
    )
    # Left out while they are on, for the same reason as a document's `edition`.
    editions_enabled: bool = Field(default=True, exclude_if=lambda value: value is True)
    documents: tuple[KnowledgeDocumentContent, ...] = Field(default=(), max_length=1000)

    @model_validator(mode="after")
    def unique_documents(self) -> Self:
        if len({document.id for document in self.documents}) != len(self.documents):
            raise ValueError("A portable knowledge base declares each document once")
        return self
