"""A curated catalog of MCP servers an organization can connect in one click.

MCP is the platform's answer to "we cannot write a connector for everything":
a client points at a server and its tools appear in the Builder with no code on
our side. But a picker that starts empty and asks for a URL is a picker nobody
uses, so the common servers are listed here with the metadata needed to connect
them.

This is deliberately a hand-maintained list rather than a mirror of the public
registry. Each entry is a small promise - that we have looked at the server, that
the auth flow works, that the description is honest - and a mirrored registry
cannot make that promise. Adding an entry is cheap; the URL is what varies.
"""

import hashlib
import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from pydantic import TypeAdapter
from pydantic_ai.mcp import infer_transport_type_from_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import catalog
from app.schemas.mcp_connection import McpPersonalField, StoredMcpTemplate


class CatalogAuth(StrEnum):
    """How a server authenticates, which is the only thing that really varies."""

    NONE = "none"
    TOKEN = "token"
    OAUTH = "oauth"


@dataclass(frozen=True)
class CatalogEntry:
    """One connectable server."""

    key: str
    name: str
    description: str
    category: str
    auth: CatalogAuth
    # Where the server lives. Empty when the client hosts it themselves and must
    # supply the URL - self-hosted databases, internal services.
    url: str = ""
    docs_url: str = ""
    # What to tell the person pasting a credential. Generic instructions are the
    # main reason token setup fails.
    token_hint: str = ""
    # The brand mark to draw, as `BrandIcon` names them. Empty falls back to a
    # monogram, which is a deliberate look rather than a missing one - every
    # icon set is finite and this catalog is not.
    icon: str = ""
    personal_fields: tuple[McpPersonalField, ...] = ()
    grant: UUID | None = None

    def __post_init__(self) -> None:
        fields = self.personal_fields
        if not fields:
            return
        if (
            self.auth != CatalogAuth.TOKEN
            or not self.url.startswith("https://")
            or infer_transport_type_from_url(self.url) == "sse"
        ):
            raise ValueError("Personal fields require a fixed HTTPS token server")
        if len(fields) > 12 or not any(field.required for field in fields):
            raise ValueError("Define up to twelve fields with at least one required value")
        if len({f.name for f in fields}) != len(fields) or len(
            {f.header.lower() for f in fields}
        ) != len(fields):
            raise ValueError("Each variable and header must be unique")

    @property
    def field_revision(self) -> str | None:
        """A change of endpoint or mapping invalidates previously entered credentials."""
        if not self.personal_fields:
            return None
        definition = [self.key, self.url, [f.model_dump() for f in self.personal_fields]]
        if self.grant:
            definition.append(str(self.grant))
        return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()


# Loaded from data rather than written out here: the entries are pure metadata,
# and `catalog.load` validates every field against `CatalogEntry` at import -
# a malformed entry refuses to start the app instead of vanishing from the
# picker. The file lives beside the other deployment catalogs and the custom
# icons that may accompany an entry.
CATALOG: tuple[CatalogEntry, ...] = catalog.load(
    "mcp_servers.json", TypeAdapter(tuple[CatalogEntry, ...])
)

BY_KEY: dict[str, CatalogEntry] = {entry.key: entry for entry in CATALOG}


_ORG_TEMPLATE = re.compile(r"org-[a-z0-9][a-z0-9-]{0,25}-([0-9a-f]{32})")


def template_owner(key: str) -> UUID | None:
    """Organization definitions occupy a distinct namespace in personal accounts."""
    matched = _ORG_TEMPLATE.fullmatch(key)
    return UUID(hex=matched[1]) if matched else None


def binding_name(key: str) -> str:
    """Keep the organization UUID on the binding and out of the model's tool names."""
    return key.removeprefix("org-").rsplit("-", 1)[0] if template_owner(key) else key


def template_entry(key: str, data: StoredMcpTemplate) -> CatalogEntry:
    return CatalogEntry(
        key=key,
        name=data.name,
        description=data.description,
        category="custom",
        auth=CatalogAuth.TOKEN,
        url=data.url,
        personal_fields=data.personal_fields,
        grant=data.grant,
    )


async def organization_entries(db: AsyncSession, organization_id: UUID) -> tuple[CatalogEntry, ...]:
    from app.repositories import organization_repo

    org = await organization_repo.get_by_id(db, organization_id)
    return (
        tuple(
            template_entry(key, StoredMcpTemplate.model_validate(raw))
            for key, raw in (org.mcp_field_templates or {}).items()
            if template_owner(key) == organization_id
        )
        if org
        else ()
    )


async def member_entry(db: AsyncSession, key: str, user_id: UUID) -> CatalogEntry | None:
    from app.repositories import member_repo

    owner = template_owner(key)
    if owner is None:
        return get_entry(key)
    if not await member_repo.get_active(db, organization_id=owner, user_id=user_id):
        return None
    return await entry_for(db, key, organization_id=owner)


async def entry_for(db: AsyncSession, key: str, *, organization_id: UUID) -> CatalogEntry | None:
    """The entry an organization can name by this key: a curated one, or one of its own."""
    return (await entries_for(db, {key}, organization_id=organization_id)).get(key)


async def entries_for(
    db: AsyncSession, keys: Collection[str], *, organization_id: UUID
) -> dict[str, CatalogEntry]:
    """What :func:`entry_for` finds for each of several keys, by key."""
    found = {key: entry for key in keys if (entry := get_entry(key))}
    if any(template_owner(key) == organization_id for key in keys):
        templates = await organization_entries(db, organization_id)
        found |= {entry.key: entry for entry in templates if entry.key in keys}
    return found


def matching(
    query: str, *, category: str = "", templates: tuple[CatalogEntry, ...] = ()
) -> tuple[CatalogEntry, ...]:
    """Curated entries a query matches, in catalog order.

    Catalog order rather than a ranking: the file is ordered by how likely
    somebody is to want the entry, which is a judgement no substring test
    improves on at a hundred rows. The registry needs ranking because it has five
    thousand and no such order.
    """
    found = templates + CATALOG
    if category:
        found = tuple(entry for entry in found if entry.category == category)
    needle = query.strip().casefold()
    if not needle:
        return found
    return tuple(
        entry
        for entry in found
        if needle == entry.key.casefold()
        or needle in entry.name.casefold()
        or needle in entry.description.casefold()
        or needle in entry.url.casefold()
        or needle in entry.category.casefold()
    )


def get_entry(key: str) -> CatalogEntry | None:
    return BY_KEY.get(key)
