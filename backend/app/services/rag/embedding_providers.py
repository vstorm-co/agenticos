"""Who can serve a collection's embedding model, and at what address.

A collection's embedding *model* is frozen at creation and has to be: the vector
column is created at that model's width, so a second model's vectors either cannot
be written or are compared against the first model's as though they meant the same
thing. Nothing here changes that.

What was frozen by accident is **whose endpoint answers**. Every embedding request
went to `https://openrouter.ai/api/v1`, hardcoded in `EmbeddingService`, and the
only choice a collection had was which vault key paid for it - so an organization
holding an OpenAI key could not use it, a key rotated onto another account meant
recreating the collection and re-ingesting every document, and a collection could
send one vendor's credential to another vendor's address without anything
objecting.

The provider is a per-collection choice now, and a changeable one, because the
thing that must not change is unaffected: the same model at the same width
produces vectors in the same space wherever it is served from. Swapping the
provider re-points the address and the credential; swapping the model would
invalidate every vector already stored, which is why one is editable and the
other is not.

Which providers, and which of their models, is **data** -
`app/core/catalog/embedding_providers.json` - for the reason `image_models.json`
is: an id, an address and a width per model is not code, and adding a provider
released this quarter should not be a diff in three modules. What interprets an
entry stays here.

Hosted providers use their OpenAI-compatible endpoints or, for AWS Bedrock,
the regional native runtime. The region comes from the organization's AWS
credential. Ollama runs on the deployment's own network and uses a keyless
service connection to locate its endpoint.

Another is not a vendor either. `openai_compatible` is any endpoint that speaks
that route - a gateway, a self-hosted server - so the file states neither a model
nor a width: the model is whatever the organization types, and the width is what the
connection's test measured. It is reached through a service connection that may hold
the key the endpoint wants.
"""

from dataclasses import dataclass

from pydantic import TypeAdapter

from app.core import catalog
from app.core.field_errors import refused_field
from app.core.secret_kinds import SecretKind
from app.services import model_catalog
from app.services.rag.bedrock_embedding_models import foundation_model

MAX_MEASURED_DIM = 4000
"""The widest vector the vector store can index: HNSW over `halfvec` stops there."""


@dataclass(frozen=True)
class EmbeddingModelEntry:
    """One model a provider serves, and the width it answers at."""

    model: str
    dim: int


@dataclass(frozen=True)
class EmbeddingProviderEntry:
    """One provider a collection may embed through, as the catalog file states it."""

    provider: str
    name: str
    # None when the address comes from a service connection or an AWS region.
    base_url: str | None
    keyless: bool
    models: tuple[EmbeddingModelEntry, ...]
    # Custom connections can serve a model whose width is measured by a test.
    any_model: bool = False
    secret_kind: SecretKind = SecretKind.API_KEY

    @property
    def via_connection(self) -> bool:
        """Whether a collection on this provider names a service connection."""
        return self.keyless or self.any_model

    def serves(self, model: str, dim: int) -> bool:
        """Whether this provider answers for `model` at exactly `dim`."""
        if self.any_model:
            return bool(model) and 1 <= dim <= MAX_MEASURED_DIM
        return any(entry.model == model and entry.dim == dim for entry in self.models)


CATALOG: tuple[EmbeddingProviderEntry, ...] = catalog.load(
    "embedding_providers.json", TypeAdapter(tuple[EmbeddingProviderEntry, ...])
)


def providers() -> tuple[EmbeddingProviderEntry, ...]:
    """Every provider a collection may embed through, in catalog order."""
    return CATALOG


def get(provider: str) -> EmbeddingProviderEntry | None:
    """One provider, or None for an id this deployment does not offer."""
    return next((entry for entry in providers() if entry.provider == provider), None)


def model_family(provider: str, model: str) -> str:
    """Identity within a provider's catalog, independent of the invocation ID."""
    return foundation_model(model) if provider == "bedrock" else model


def same_catalog_model(provider: str, current: str, proposed: str, dim: int) -> bool:
    """Whether two listed IDs are interchangeable at the collection's width."""
    entry = get(provider)
    return (
        entry is not None
        and not entry.any_model
        and entry.serves(current, dim)
        and entry.serves(proposed, dim)
        and model_family(provider, current) == model_family(provider, proposed)
    )


def first() -> EmbeddingProviderEntry:
    """The first provider offered - what a collection created with no say gets.

    `POST /rag/collections/{name}` takes no provider, so the knowledge base it
    records needs one to be readable at all; it waits for a key through
    `PATCH /kb/{id}`, which can move it to another provider in the same request.
    Named so that the file's order is visibly load-bearing:
    `tests/test_embedding_providers.py` pins which entry this is, so reordering
    the catalog is a decision about stored rows rather than an accident.
    """
    return providers()[0]


def require(provider: str, *, model: str, dim: int) -> EmbeddingProviderEntry:
    """The provider to record, refused if it cannot serve this model at this width.

    Raises:
        BadRequestError: If the id is not one this deployment offers, or the
            provider does not serve `model` at `dim` - both named on the
            `embedding_provider` field, because that is the control that was
            wrong.
    """
    entry = get(provider)
    if entry is None:
        offered = ", ".join(item.provider for item in providers())
        raise refused_field(
            "embedding_provider",
            f"'{provider}' is not an embedding provider this build offers. Choose one of: {offered}.",
        )
    if not entry.serves(model, dim):
        raise refused_field(
            "embedding_provider",
            f"{entry.name} does not serve '{model}' at {dim} dimensions, and a collection's "
            "model and width are fixed by the vectors already in it.",
            model=model,
            dim=dim,
        )
    return entry


async def models_at(
    entry: EmbeddingProviderEntry, base_url: str
) -> tuple[EmbeddingModelEntry, ...] | None:
    """The catalog models a custom endpoint lists, or None when it cannot be asked.

    The catalog says what a provider serves at its own address; a regional
    endpoint serves a subset of that, and only the endpoint knows which. Its
    listing decides *which* models, and the catalog keeps deciding the width,
    because the listing states none. A catalog id is matched with or without the
    vendor namespace OpenRouter lists it under: the OpenAI models are stored
    bare (`text-embedding-3-small`) on rows that predate the namespaced ones.

    Args:
        entry: The provider the endpoint belongs to.
        base_url: A validated endpoint, authorized by the caller.
    """
    listed = await model_catalog.embedding_models_at(base_url)
    if listed is None:
        return None
    ids = {model.id for model in listed} | {model.id.partition("/")[2] for model in listed}
    return tuple(model for model in entry.models if model.model in ids)


async def require_served_at(
    entry: EmbeddingProviderEntry, base_url: str, *, model: str, field: str
) -> None:
    """Refuse an endpoint that lists its embedding models and leaves this one out.

    Without this a collection is created on a model its endpoint does not serve,
    and every upload then fails in the worker with "No endpoints found supporting
    your data region". An endpoint that cannot be asked is let through: the
    question is unanswered rather than answered no, and the upload says so if it
    was the wrong one.

    Raises:
        BadRequestError: On `field`, if the endpoint's listing omits `model`.
    """
    served = await models_at(entry, base_url)
    if served is None or any(item.model == model for item in served):
        return
    offered = ", ".join(item.model for item in served) or "none of this build's models"
    raise refused_field(
        field,
        f"This endpoint does not serve the embedding model '{model}'. It serves: {offered}.",
        model=model,
    )


def pricing_provider(provider: str) -> str:
    """Preserve the pricing hint for existing OpenAI-compatible gateways."""
    if provider in {"openrouter", "ollama", "openai_compatible"}:
        return "openai"
    return provider
