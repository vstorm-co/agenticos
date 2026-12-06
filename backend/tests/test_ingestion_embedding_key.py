"""The worker embeds with the collection's key, and only with it (#306).

`app/worker/tasks/rag_tasks.py` built its vector store with no `resolver=`,
the one construction of six that did not. `PgVectorStore._for_collection`
short-circuited to the deployment embedder whenever the resolver was None, so
a collection's `embedding_secret_id` and `embedding_model` were read by every
path except the one every uploaded document actually takes - and every upload
died in the worker advising the operator to set a deployment variable, about a
collection they had already given a key.

That variable is gone. There is no deployment-wide embedding credential, so
the collection's vault key is the only key there is, and a collection without a
usable one refuses with a message naming the collection and the reason. These
tests run the real resolver against a knowledge-base row and assert what the
outgoing client was actually built with, rather than that a resolver was passed.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import SecretStr

from app.core.exceptions import ConfigurationError
from app.core.secret_kinds import ApiKeySecret, SecretKind, seal_secret
from app.core.vault import VaultScope
from app.db.vector_tables import VectorScope
from app.services.embedding_resolution import EmbeddingKeySource, ResolvedEmbeddings
from app.services.rag import embedding_providers
from app.services.rag.config import RAGSettings
from app.services.rag.embeddings import EmbeddingService
from app.services.rag.vectorstore import PgVectorStore
from app.worker.tasks.rag_tasks import _announcing_resolver, _ingestion_service
from tests.embedding_responses import embedding_response

pytestmark = pytest.mark.anyio

_OPENROUTER = embedding_providers.get("openrouter")
assert _OPENROUTER is not None


def _resolved(key_source: EmbeddingKeySource, *, api_key: str = "") -> ResolvedEmbeddings:
    """A resolution for `_MODEL`, differing only in which key it ended on.

    Every case in this file is about the credential and what gets said about it,
    so the address is OpenRouter's throughout - stated once here rather than in
    nine constructions.
    """
    return ResolvedEmbeddings(
        model=_MODEL,
        dim=_DIM,
        api_key=api_key,
        key_source=key_source,
        base_url=_OPENROUTER.base_url,
        provider=_OPENROUTER.provider,
        vector_scope=VectorScope(tenant=None),
    )


_RESOLUTION = "app.services.embedding_resolution"
_EMBEDDINGS = "app.services.rag.embeddings"
_ORG = uuid.uuid4()
_MODEL = "text-embedding-3-small"
_DIM = 1536


def _knowledge_base(*, secret_id: uuid.UUID | None):
    return MagicMock(
        collection_name="handbook",
        embedding_model=_MODEL,
        embedding_dim=_DIM,
        embedding_secret_id=secret_id,
        embedding_provider="openrouter",
        embedding_base_url=None,
        organization_id=_ORG,
    )


def _vault_row(plaintext: str, *, organization_id: uuid.UUID = _ORG):
    sealed = seal_secret(
        ApiKeySecret(api_key=SecretStr(plaintext)),
        scope=VaultScope.organization(organization_id),
    )
    return MagicMock(
        sealed_secret=sealed.ciphertext,
        kind=SecretKind.API_KEY.value,
        key_version=sealed.key_version,
        purpose="openrouter",
    )


async def _store() -> PgVectorStore:
    """The store the ingestion flow actually builds.

    Built through `_ingestion_service` rather than constructed here: what
    #306 was is that helper passing no `resolver=`, so a test that wires one
    itself would pass against the bug it exists to catch. The engine is a
    stand-in so no test here can open a live connection; these tests exercise
    `_for_collection`, which never touches it.
    """
    with patch(
        "app.worker.tasks.rag_tasks.create_async_engine",
        return_value=MagicMock(dispose=AsyncMock()),
    ):
        async with _ingestion_service(
            processor=MagicMock(), organization_id=None, scope=VectorScope(tenant=None)
        ) as service:
            store = service.store
    assert isinstance(store, PgVectorStore)
    return store


class _CapturedOpenAI:
    """Stands in for the OpenAI SDK, recording what key it was built with."""

    def __init__(self) -> None:
        self.api_keys: list[str] = []
        self.embedded: list[list[str]] = []

    def __call__(
        self, *, api_key: str, base_url: str | None = None, max_retries: int = 0
    ) -> MagicMock:
        assert max_retries == 0
        self.api_keys.append(api_key)

        def create(*, model: str, input: list[str], encoding_format: str) -> MagicMock:
            self.embedded.append(input)
            assert encoding_format == "float"
            return embedding_response([[0.0] * _DIM for _ in input])

        return MagicMock(embeddings=MagicMock(with_raw_response=MagicMock(create=create)))


@asynccontextmanager
async def _the_flows_embedder(
    *,
    secret_id: uuid.UUID | None,
    vault_row: object,
    unseals_to_something_else: bool = False,
) -> AsyncIterator[tuple[EmbeddingService, int, _CapturedOpenAI]]:
    """The embedder the flow's store hands out for `handbook`, and the SDK it uses.

    Patched at two edges only - the repositories the resolver reads and the
    OpenAI client it ends up constructing. Everything between is the production
    path, which is the point: the bug was one argument missing in the middle
    of it. Stays open for the caller's assertions because the SDK stub has to
    still be in place when the embedding is actually requested.
    """
    openai = _CapturedOpenAI()
    with ExitStack() as patches:
        db_ctx = patches.enter_context(patch(f"{_RESOLUTION}.get_db_context"))
        bases = patches.enter_context(patch(f"{_RESOLUTION}.knowledge_base_repo"))
        secrets = patches.enter_context(patch(f"{_RESOLUTION}.organization_secret_repo"))
        patches.enter_context(patch(f"{_EMBEDDINGS}.OpenAI", openai))
        if unseals_to_something_else:
            patches.enter_context(
                patch(f"{_RESOLUTION}.unseal_secret", return_value=MagicMock(spec=[]))
            )

        db_ctx.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        db_ctx.return_value.__aexit__ = AsyncMock(return_value=False)
        bases.get_for_collection = AsyncMock(return_value=_knowledge_base(secret_id=secret_id))
        secrets.get = AsyncMock(return_value=vault_row)
        secrets.authorization_generation = AsyncMock(
            return_value=None if vault_row is None else uuid.uuid4()
        )

        embedder, dim = await (await _store())._for_collection("handbook")
        yield embedder, dim, openai


class TestTheCollectionsKeyPays:
    async def test_a_collection_with_a_vault_key_indexes_with_it(self):
        """The reported crash, and the assertion that fixes it.

        The organization pays for its own embeddings. Before the resolver was
        wired here, this raised `ConfigurationError` telling the operator to
        set a deployment variable.
        """
        async with _the_flows_embedder(
            secret_id=uuid.uuid4(),
            vault_row=_vault_row("sk-org-own-key"),
        ) as (embedder, dim, openai):
            vector = embedder.embed_query("what is the refund policy")

        assert openai.api_keys == ["sk-org-own-key"]
        assert openai.embedded == [["what is the refund policy"]]
        assert (dim, len(vector)) == (_DIM, _DIM)

    async def test_the_request_goes_to_the_collections_provider(self):
        """The address travels with the key: a key stored for one provider is
        never sent to another's endpoint."""
        openai_row = _vault_row("sk-org-own-key")
        openai_row.purpose = "openai"
        with patch(f"{_RESOLUTION}.knowledge_base_repo") as bases:
            bases.get_for_collection = AsyncMock(
                return_value=MagicMock(
                    collection_name="handbook",
                    embedding_model=_MODEL,
                    embedding_dim=_DIM,
                    embedding_secret_id=uuid.uuid4(),
                    embedding_provider="openai",
                    embedding_base_url=None,
                    organization_id=_ORG,
                )
            )
            with (
                patch(f"{_RESOLUTION}.get_db_context") as db_ctx,
                patch(f"{_RESOLUTION}.organization_secret_repo") as secrets,
            ):
                db_ctx.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
                db_ctx.return_value.__aexit__ = AsyncMock(return_value=False)
                secrets.get = AsyncMock(return_value=openai_row)
                secrets.authorization_generation = AsyncMock(return_value=uuid.uuid4())
                embedder, _ = await (await _store())._for_collection("handbook")

        assert embedder.provider._base_url == "https://api.openai.com/v1"

    async def test_a_keyless_collection_gets_a_client_for_the_deployments_own_endpoint(self):
        """An Ollama collection (#1632): the flow's embedder is built for the
        address of the service connection it names, with no vault opened and no refusal for
        the key it does not have - and nothing said in the flow log, because a
        keyless resolution is not a degraded one."""
        with (
            patch(f"{_RESOLUTION}.knowledge_base_repo") as bases,
            patch(f"{_RESOLUTION}.service_connection_repo") as services,
            patch(f"{_RESOLUTION}.get_db_context") as db_ctx,
            patch(f"{_RESOLUTION}.organization_secret_repo") as secrets,
        ):
            bases.get_for_collection = AsyncMock(
                return_value=MagicMock(
                    collection_name="handbook",
                    embedding_model="nomic-embed-text",
                    embedding_dim=768,
                    embedding_secret_id=None,
                    embedding_provider="ollama",
                    embedding_endpoint_id=uuid.uuid4(),
                    organization_id=None,
                )
            )
            services.get_visible = AsyncMock(
                return_value=MagicMock(
                    base_url="http://ollama:11434/v1",
                    is_active=True,
                    requires_key=False,
                    price_per_million_tokens=None,
                )
            )
            db_ctx.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_ctx.return_value.__aexit__ = AsyncMock(return_value=False)
            secrets.get = AsyncMock()
            embedder, dim = await (await _store())._for_collection("handbook")

        assert dim == 768
        assert embedder.provider._base_url == "http://ollama:11434/v1"
        assert embedder.provider._keyless is True
        secrets.get.assert_not_called()

    async def test_a_collection_that_chose_no_key_refuses_and_says_to_choose_one(self):
        """There is no deployment key to fall back to. The refusal names the
        collection and tells the reader what to do, instead of advising a
        variable that does not exist."""
        async with _the_flows_embedder(secret_id=None, vault_row=None) as (
            embedder,
            _,
            openai,
        ):
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")

        assert "'handbook'" in refusal.value.message
        assert "names no vault key" in refusal.value.message
        assert "OPENROUTER_API_KEY" not in refusal.value.message
        assert openai.api_keys == []

    def test_a_store_cannot_be_built_without_a_resolver(self):
        """The default is what made forgetting silent for five call sites.

        Five constructions passed a resolver and one did not, and nothing -
        not a type error, not a test, not a log line - distinguished the sixth
        from a deliberate deployment-wide store.
        """
        with pytest.raises(TypeError):
            PgVectorStore(  # ty: ignore[missing-argument]  - that is the assertion
                settings=RAGSettings(), embedding_service=EmbeddingService(settings=RAGSettings())
            )

    async def test_two_collections_on_one_key_do_not_share_each_others_name(self):
        """The embedder cache is keyed by collection as well as by credential.

        It was keyed by (model, key) alone, which is fine while a service is
        only an HTTP client - but it now carries the sentence a refusal prints,
        so the second collection to embed on a shared key would have been
        refused in the first one's name.
        """
        store = await _store()
        resolutions = {
            "handbook": _resolved(EmbeddingKeySource.SECRET_MISSING),
            "policies": _resolved(EmbeddingKeySource.NONE_CHOSEN),
        }
        store._resolver = AsyncMock(side_effect=lambda name, org=None: resolutions[name])

        origins = []
        for collection in resolutions:
            embedder, _ = await store._for_collection(collection)
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")
            origins.append(refusal.value.details["key_origin"])

        assert "'handbook'" in origins[0] and "no longer in this organization's vault" in origins[0]
        assert "'policies'" in origins[1] and "names no vault key" in origins[1]


class TestWhenTheChosenKeyCannotBeUsed:
    """Three refusals that must degrade, and say that they did.

    The resolver deliberately degrades rather than raising - whose key pays
    must not decide whether the collection's row can be read - so the only
    thing that can carry the failure to an operator is the message.
    """

    @pytest.mark.security
    async def test_a_secret_from_another_organization_is_not_readable(self):
        """The repository scopes every read by `organization_id`, so a secret
        id belonging to another tenant simply is not found - the same answer as
        a deleted one, and never that tenant's key."""
        async with _the_flows_embedder(secret_id=uuid.uuid4(), vault_row=None) as (
            embedder,
            _,
            openai,
        ):
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")

        assert "no longer in this organization's vault" in refusal.value.message
        assert openai.api_keys == []

    async def test_a_deleted_key_says_which_key_is_gone(self):
        """The reported error, on the collection that most deserves a better one.

        It used to read "Set OPENROUTER_API_KEY in the backend environment and
        restart" - true of the deployment, useless to the person who had
        already chosen a key that has since been removed from the vault.
        """
        async with _the_flows_embedder(secret_id=uuid.uuid4(), vault_row=None) as (
            embedder,
            _,
            openai,
        ):
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")

        assert "'handbook'" in refusal.value.message
        assert "no longer in this organization's vault" in refusal.value.message
        assert openai.api_keys == []

    async def test_an_unsealable_key_says_so_instead_of_naming_a_variable(self):
        broken = MagicMock(
            sealed_secret="not-a-ciphertext", kind=SecretKind.API_KEY.value, key_version=1
        )

        async with _the_flows_embedder(secret_id=uuid.uuid4(), vault_row=broken) as (
            embedder,
            _,
            openai,
        ):
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")

        assert "'handbook'" in refusal.value.message
        assert "could not be unsealed" in refusal.value.message
        assert refusal.value.details["key_origin"]
        assert openai.api_keys == []

    async def test_a_secret_of_the_wrong_kind_says_which_collection_chose_it(self):
        async with _the_flows_embedder(
            secret_id=uuid.uuid4(),
            vault_row=_vault_row("sk-org-key"),
            unseals_to_something_else=True,
        ) as (embedder, _, _openai):
            with pytest.raises(ConfigurationError) as refusal:
                embedder.embed_query("anything")

        assert "'handbook'" in refusal.value.message
        assert "does not hold the credential type the provider requires" in refusal.value.message


class TestWhatTheWorkerLogSays:
    """A degraded credential is said once, in the worker's log, where the job's
    failure is read; a normal one is not. The resolver itself only degrades -
    its own `logger.warning` is about the vault, not about this collection."""

    _LOGGER = "app.worker.tasks.rag_tasks"

    def _said(self, caplog: pytest.LogCaptureFixture) -> list[str]:
        return [record.getMessage() for record in caplog.records if record.name == self._LOGGER]

    async def _resolution(self, key_source: EmbeddingKeySource, caplog: pytest.LogCaptureFixture):
        resolved = _resolved(key_source, api_key="sk-org")
        with (
            caplog.at_level("WARNING", logger=self._LOGGER),
            patch(
                "app.worker.tasks.rag_tasks.embeddings_for_collection",
                new=AsyncMock(return_value=resolved),
            ),
        ):
            answer = await _announcing_resolver(None)("handbook")
        return answer, self._said(caplog)

    async def test_a_degraded_credential_is_announced_with_the_reason(self, caplog):
        answer, said = await self._resolution(EmbeddingKeySource.SECRET_MISSING, caplog)

        assert answer is not None
        [line] = said
        assert "no longer in this organization's vault" in line
        assert "'handbook'" in line

    async def test_a_collection_embedding_on_the_key_it_chose_says_nothing(self, caplog):
        _, said = await self._resolution(EmbeddingKeySource.ORGANIZATION, caplog)

        assert said == []

    async def test_a_collection_that_chose_no_key_is_announced_too(self, caplog):
        """With no deployment key to fall back to, a collection that names none
        is a collection that cannot index, and the job says so."""
        _, said = await self._resolution(EmbeddingKeySource.NONE_CHOSEN, caplog)

        [line] = said
        assert "names no vault key" in line

    async def test_a_collection_no_knowledge_base_claims_says_nothing(self, caplog):
        with (
            caplog.at_level("WARNING", logger=self._LOGGER),
            patch(
                "app.worker.tasks.rag_tasks.embeddings_for_collection",
                new=AsyncMock(return_value=None),
            ),
        ):
            assert await _announcing_resolver(None)("unclaimed") is None

        assert self._said(caplog) == []

    async def test_one_collection_is_announced_once_however_often_it_resolves(self, caplog):
        """Indexing one document resolves twice - once to create the table,
        once to embed - and a sync of two hundred files would otherwise print
        four hundred copies of the line that exists to be noticed. Each
        collection still gets its own."""
        resolutions = {
            name: _resolved(EmbeddingKeySource.SECRET_MISSING) for name in ("handbook", "policies")
        }
        with (
            caplog.at_level("WARNING", logger=self._LOGGER),
            patch(
                "app.worker.tasks.rag_tasks.embeddings_for_collection",
                new=AsyncMock(side_effect=lambda name, org=None: resolutions[name]),
            ),
        ):
            resolve = _announcing_resolver(None)
            for name in ("handbook", "handbook", "policies", "handbook"):
                await resolve(name)

        assert [line.split("'")[1] for line in self._said(caplog)] == ["handbook", "policies"]

    async def test_a_second_job_reports_a_credential_that_is_still_broken(self, caplog):
        """The set lives on the resolver, which lives on the ingestion service,
        which is built per job - so silence never outlasts the job that earned it."""
        resolved = _resolved(EmbeddingKeySource.SECRET_UNUSABLE)
        with (
            caplog.at_level("WARNING", logger=self._LOGGER),
            patch(
                "app.worker.tasks.rag_tasks.embeddings_for_collection",
                new=AsyncMock(return_value=resolved),
            ),
        ):
            await _announcing_resolver(None)("handbook")
            await _announcing_resolver(None)("handbook")

        assert len(self._said(caplog)) == 2
