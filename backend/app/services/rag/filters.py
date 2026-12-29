"""The typed retrieval filter contract (FA-039).

Two separate inputs meet only inside the vector store:

- :class:`RetrievalFilters` — the *business* filters, caller/model-supplied,
  validated, all optional, **narrowing only**. It carries no tenant and no
  authorization field, so a caller cannot even name them.
- :class:`RetrievalScope` — the *server-trusted* restrictions (the tenant
  conjunct now; a per-document authorization slot for FA-037 later), built
  exclusively from `ctx` / `AgentDeps`, never from a request or tool
  parameter.

The retrieval service composes `scope AND filters` into a
:class:`RetrievalQuery` and hands the store one structured object; each backend
translates it to its own query. The service builds no SQL and speaks no DSL.

Why widening is structurally impossible: business filters and scope are
different types built in different places, the store ANDs the scope conjuncts
into every query unconditionally, and a conjunction can only shrink a result
set. A supplied filter can only narrow.

This module is trust-boundary validation, so it is held to the 100% coverage
gate (unlike the template-inherited rest of `app/services/rag/*`).
"""

import re
from dataclasses import replace
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.field_errors import refused_field
from app.db.vector_tables import VectorScope
from app.services.rag.config import PARSER_FORMATS
from app.services.rag.models import VectorDocumentId

# The closed vocabulary `document_type` is validated against. It is the stored
# `filetype` — a file extension without the leading dot — for every format any
# parser can ingest (FA-039 P1: the portable technical canonical). A richer
# semantic taxonomy (`document_category`) is deferred pending issue-owner
# confirmation; do not overload `document_type` with it.
DOCUMENT_TYPE_VOCABULARY: frozenset[str] = frozenset(
    ext.lstrip(".") for formats in PARSER_FORMATS.values() for ext in formats
)


# The same closed vocabulary as an enum so the agent tool can publish it as a
# closed tool schema (FA-039 §2.1, PR #1656): the model reads the legal document
# types straight out of the function schema, exactly as it does for `source`,
# instead of guessing a value like "PDF" or "application/pdf" that only trips a
# post-call `ModelRetry`. Derived from the one set the API validator enforces, so
# the schema and the validation cannot drift. Every current value is a valid
# identifier, so the member name is the extension itself.
DocumentType = StrEnum("DocumentType", {value: value for value in sorted(DOCUMENT_TYPE_VOCABULARY)})


class Source(StrEnum):
    """The canonical ingestion-origin values, set in code at the call site.

    A closed vocabulary known at build time — the four origins the pipeline
    stamps: an upload, the local-directory sync, and the two registered
    connectors. A new connector adds a value here in the same commit that adds
    the connector. Exposed as an enum on the agent tool so the model reads the
    legal set straight out of the function schema and cannot guess wrong.
    """

    UPLOAD = "upload"
    LOCAL = "local"
    GDRIVE = "gdrive"
    S3 = "s3"


SOURCE_VOCABULARY: frozenset[str] = frozenset(Source)


class RetrievalFilters(BaseModel):
    """Business filters, caller/model-supplied, narrowing only.

    Semantics: **within a field, multiple values are OR; across fields, AND.**
    Tri-state and explicit — `None` (the field is absent) imposes no
    restriction, a non-empty list is an allow-list, and an **empty list is
    rejected** (a supplied-but-empty filter is a caller error, never silently
    "match everything"). Missing-field behaviour is fail-closed: when a filter
    on dimension X is supplied, a chunk that lacks X does not match.

    `extra="forbid"` is the guard for the API body: a caller that smuggles
    `organization_id` or any non-whitelisted key is rejected, making the trust
    boundary testable rather than only structural. (At the agent tool the typed
    signature is the whitelist, so a smuggled key never reaches this model.)
    """

    model_config = ConfigDict(extra="forbid")

    source: list[str] | None = Field(
        default=None, description="Ingestion origins to include (OR within the field)."
    )
    document_type: list[str] | None = Field(
        default=None, description="Document types (stored filetype/extension) to include."
    )
    organizational_unit: list[str] | None = Field(
        default=None, description="Organizational-unit tags to include."
    )
    date_from: date | None = Field(
        default=None, description="Inclusive lower bound on the document date."
    )
    date_to: date | None = Field(
        default=None, description="Inclusive upper bound on the document date."
    )
    parent_doc_id: VectorDocumentId | None = Field(
        default=None,
        description="Restrict to one vector document (a narrowing hint, not authority).",
    )

    @field_validator("source", "document_type", "organizational_unit")
    @classmethod
    def _reject_empty_list(cls, value: list[str] | None) -> list[str] | None:
        # Tri-state: a supplied-but-empty allow-list is ambiguous, so it is a
        # caller error rather than "match everything" (fail-open closed).
        if value is not None and len(value) == 0:
            raise ValueError("must be a non-empty list of values, or omitted entirely")
        return value

    @field_validator("document_type")
    @classmethod
    def _reject_unknown_document_type(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        unknown = sorted(v for v in value if v not in DOCUMENT_TYPE_VOCABULARY)
        if unknown:
            raise ValueError(
                f"unknown document_type value(s): {', '.join(unknown)}; "
                f"known types: {', '.join(sorted(DOCUMENT_TYPE_VOCABULARY))}"
            )
        return value

    @field_validator("source")
    @classmethod
    def _reject_unknown_source(cls, value: list[str] | None) -> list[str] | None:
        # `source` is a build-time-closed vocabulary set in code at the ingest
        # call site (an upload, the local sync, a registered connector), so the
        # agent tool types it as `list[Source]`. The API boundary reaches this
        # model with plain strings, so it is validated here too - an unknown value
        # is a caller error refused up front rather than a filter that silently
        # matches nothing, the same contract `document_type` holds.
        if value is None:
            return value
        unknown = sorted(v for v in value if v not in SOURCE_VOCABULARY)
        if unknown:
            raise ValueError(
                f"unknown source value(s): {', '.join(unknown)}; "
                f"known sources: {', '.join(sorted(SOURCE_VOCABULARY))}"
            )
        return value

    @model_validator(mode="after")
    def _ordered_date_range(self) -> RetrievalFilters:
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError("date_from must be on or before date_to")
        return self


class TenantScope(BaseModel):
    """The security-bearing scope: a non-null tenant, plus the FA-037 slot.

    `organization_id` is non-null by construction — the store ANDs it into
    every query, and there is no default and no fallback to an unscoped search.
    `knowledge_base_id` narrows that to one base's chunks (#2537), with the
    unfiled ones of the tenant when `takes_unfiled`.
    `authorized_document_ids` is the FA-037 per-document authorization slot:
    `None` means the slot is unset (no per-document narrowing), while a
    **populated-but-empty** set means match nothing (empty-denies-all), so a
    resolver that returns "no documents" can never read as "all documents".
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["tenant"] = "tenant"
    organization_id: UUID
    authorized_document_ids: frozenset[VectorDocumentId] | None = None
    # The knowledge base searched, when the caller resolved one: its chunks, and
    # the unfiled ones of this tenant when `takes_unfiled` (#2537, `VectorScope`).
    knowledge_base_id: UUID | None = None
    takes_unfiled: bool = True
    additional_knowledge_base_ids: tuple[UUID, ...] = ()

    def vectors(self) -> VectorScope:
        """The same restriction as the store's row-level operations take it."""
        return VectorScope(
            tenant=self.organization_id,
            knowledge_base_id=self.knowledge_base_id,
            takes_unfiled=self.takes_unfiled,
            additional_knowledge_base_ids=self.additional_knowledge_base_ids,
        )


class AppScope(BaseModel):
    """The scope for an app-scoped base: the deployment-wide collection every
    organization reads.

    An app-scoped ingest stamps no tenant onto its rows (`KnowledgeBase.vector_tenant
    is None`, #1688), so `TenantScope`'s equality conjunct - built for an org base -
    matches none of them: an ordinary caller reading an app-scoped base had no
    scope shape that matched its own untagged rows, and searched it as if it were
    always empty. This is that shape: it ANDs `tenant IS NULL` rather than an
    equality, so it narrows exactly as `TenantScope` does and reads no other
    organization's rows.

    It is also the shape of a personal base outside any organization, which has
    no tenant either: `knowledge_base_id` keeps the two apart, and such a base has
    `takes_unfiled` off, since the unfiled rows with no tenant are the app
    scope's only with explicit operator provenance (#2537, #2773). Missing or
    document origin never becomes deployment-wide merely by claiming the name.

    Unlike `UnscopedScope`, this is reachable by an ordinary caller - whenever the
    knowledge base it resolved to (through `CollectionAccessService`, or the
    store's own `resolve_scope`) has no tenant - not only the named maintenance
    paths.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["app"] = "app"
    authorized_document_ids: frozenset[VectorDocumentId] | None = None
    # As on `TenantScope`. A personal base outside any organization also has no
    # tenant and searches through this shape, with `takes_unfiled` off (#2537).
    knowledge_base_id: UUID | None = None
    takes_unfiled: bool = True
    additional_knowledge_base_ids: tuple[UUID, ...] = ()

    def vectors(self) -> VectorScope:
        """The same restriction as the store's row-level operations take it."""
        return VectorScope(
            tenant=None,
            operator_unfiled_only=True,
            knowledge_base_id=self.knowledge_base_id,
            takes_unfiled=self.takes_unfiled,
            additional_knowledge_base_ids=self.additional_knowledge_base_ids,
        )


class UnscopedScope(BaseModel):
    """The single maintenance marker: no tenant conjunct.

    Reachable only from the named cross-tenant maintenance paths (the
    `rag-search` CLI / app-admin), never from an ordinary API or agent-tool
    caller. The store ANDs no tenant predicate for this variant.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["unscoped"] = "unscoped"


# A discriminated scope: tenant-scoped (an org base), app-scoped (the
# deployment-wide base every organization reads), or the explicit unscoped
# maintenance marker. There is no fourth "implicitly unscoped" state — neither
# `TenantScope` nor `AppScope` can be built without naming which one it is.
RetrievalScope = Annotated[TenantScope | AppScope | UnscopedScope, Field(discriminator="kind")]


def scope_for(vectors: VectorScope) -> TenantScope | AppScope:
    """The search scope matching a knowledge base's own vector scope (#1684, #2537).

    `vectors` is a `KnowledgeBase.vector_scope`, or what
    `BaseVectorStore.resolve_scope` returns: the base's tenant - an organization's
    id, `None` for an app-scoped base every organization reads or a collection no
    base claims - and the base itself. Built from the *base*, already authorized
    by the caller - never from a caller's own organization id directly, which is
    what let a caller's raw `organization_id` stand in for an app-scoped base's
    `None` and search it as always-empty.
    """
    if vectors.tenant is None:
        return AppScope(
            knowledge_base_id=vectors.knowledge_base_id,
            takes_unfiled=vectors.takes_unfiled,
            additional_knowledge_base_ids=vectors.additional_knowledge_base_ids,
        )
    return TenantScope(
        organization_id=vectors.tenant,
        knowledge_base_id=vectors.knowledge_base_id,
        takes_unfiled=vectors.takes_unfiled,
        additional_knowledge_base_ids=vectors.additional_knowledge_base_ids,
    )


class DocumentSelection(BaseModel):
    """Which stored documents one search reads, worked out by the server.

    Narrowing only, like a filter, but no caller can write one: the request body
    and the agent's tool name a document and an edition, and
    `app.services.rag.document_lookup` turns the names into ids inside the scope.
    A search nobody narrowed leaves out the older editions (`without`) and never
    lists what it allows, because a gap draft being checked has no document id
    and an allow-list would hide it. `or_drafts` lets one through `only` too.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    only: frozenset[str] | None = None
    without: frozenset[str] = frozenset()
    or_drafts: bool = False


class RetrievalQuery(BaseModel):
    """The composed object the store receives: scope AND business filters AND selection."""

    model_config = ConfigDict(frozen=True)

    scope: RetrievalScope
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    selection: DocumentSelection = Field(default_factory=DocumentSelection)

    @property
    def organization_id(self) -> UUID | None:
        """The tenant this query embeds and filters through, or None when unscoped.

        Used both for the mandatory tenant WHERE conjunct and to scope embedding
        resolution to the right tenant (a shared collection name must embed on
        its own organization's key, #913).
        """
        return self.scope.organization_id if isinstance(self.scope, TenantScope) else None


def compose(
    scope: RetrievalScope,
    filters: RetrievalFilters | None,
    selection: DocumentSelection | None = None,
) -> RetrievalQuery:
    """Compose a server scope with optional business filters and a selection into one query."""
    return RetrievalQuery(
        scope=scope,
        filters=filters or RetrievalFilters(),
        selection=selection or DocumentSelection(),
    )


# The whole trimmed legacy string must be exactly this, anchored - a full match,
# never a substring extraction. Substring extraction silently discarded any
# other clause a caller wrote, quietly widening the result versus their intent.
_LEGACY_PARENT_DOC_ID_RE = re.compile(r'^parent_doc_id\s*==\s*"([^"]+)"$')


def resolve_legacy_filter(
    filter_str: str | None, filters: RetrievalFilters | None
) -> RetrievalFilters | None:
    """Fold a deprecated `filter` string into the typed `filters` (FA-039 L5 shim).

    The only accepted legacy string is a full-match `parent_doc_id == "<id>"`;
    any other text is refused rather than silently ignored (which read as
    "honored" while discarding every clause). Supplying both `filter` and
    `filters.parent_doc_id` is a conflict - refused even when the values are
    equal, so there is one unambiguous source and no silent overwrite that could
    widen the caller's intent.

    Returns the effective `RetrievalFilters` (or the untouched `filters` when no
    legacy string is present).
    """
    if not filter_str:
        return filters
    match = _LEGACY_PARENT_DOC_ID_RE.match(filter_str.strip())
    if match is None:
        raise refused_field(
            "filter",
            'The deprecated filter string accepts only parent_doc_id == "<id>"; '
            "use the structured filters object instead",
        )
    if filters is not None and filters.parent_doc_id is not None:
        raise refused_field(
            "filter",
            "Supply parent_doc_id through either the deprecated filter string or "
            "filters.parent_doc_id, not both",
        )
    doc_id = VectorDocumentId(match.group(1))
    if filters is None:
        return RetrievalFilters(parent_doc_id=doc_id)
    return filters.model_copy(update={"parent_doc_id": doc_id})


def _without_bases(scope: VectorScope) -> VectorScope:
    return replace(scope, knowledge_base_id=None, additional_knowledge_base_ids=())


def can_union(bound: VectorScope, other: VectorScope) -> bool:
    """Whether a base of `other`'s scope can be read in one search with `bound`'s.

    A collection name is not unique (#2537), and one search reads one scope per
    name. Two bases sharing a name read as one only when everything but the
    bases themselves agrees - the tenant, and which unfiled chunks they take -
    since the store applies that once to the whole union.
    """
    return _without_bases(bound) == _without_bases(other)


def bind_collection(
    names: list[str], scopes: dict[str, VectorScope], name: str, scope: VectorScope
) -> None:
    """Add a base to the collections one search reads, joining one already bound to `name`.

    `names` lists each collection once; `scopes` gives each name the union of
    its bases, so two bases sharing a name are both read and their same-named
    siblings are not.

    Raises:
        ValueError: The name is bound to a base `can_union` cannot join this
            one with, or `scope` names no base to join. The caller checks for
            the first and only binds bases; reaching here is a bug.
    """
    joined = scope.knowledge_base_id
    if joined is None:
        raise ValueError(f"collection {name!r} cannot bind a scope without a knowledge base")
    bound = scopes.get(name)
    if bound is None:
        names.append(name)
        scopes[name] = scope
        return
    if bound.knowledge_base_id is None or not can_union(bound, scope):
        raise ValueError(f"collection {name!r} is already bound under another scope")
    scopes[name] = replace(
        bound,
        additional_knowledge_base_ids=(
            *bound.additional_knowledge_base_ids,
            joined,
            *scope.additional_knowledge_base_ids,
        ),
    )


__all__ = [
    "DOCUMENT_TYPE_VOCABULARY",
    "SOURCE_VOCABULARY",
    "AppScope",
    "DocumentSelection",
    "DocumentType",
    "RetrievalFilters",
    "RetrievalQuery",
    "RetrievalScope",
    "Source",
    "TenantScope",
    "UnscopedScope",
    "bind_collection",
    "can_union",
    "compose",
    "resolve_legacy_filter",
    "scope_for",
]
