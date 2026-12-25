import json
import logging
from abc import ABC, abstractmethod
from contextlib import closing
from random import uniform
from time import monotonic, sleep
from typing import TYPE_CHECKING, Annotated

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
)
from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    OpenAIError,
    PermissionDeniedError,
    UnprocessableEntityError,
)
from pydantic import BaseModel, Field, FiniteFloat, StrictInt, TypeAdapter, ValidationError
from pydantic_ai.usage import RequestUsage

from app.agents.capabilities.budget import (
    price_request,
    record_ambient_cost,
    record_ambient_usage,
    require_ambient_price,
)
from app.core.blocking import run_blocking_settled
from app.core.exceptions import BadRequestError as BudgetPolicyError
from app.core.exceptions import ConfigurationError, EmbeddingBudgetError, ExternalServiceError
from app.core.secret_kinds import AwsCredentialsSecret
from app.schemas.token_pricing import TokenPricing
from app.services.rag import bedrock_embedding_models, embedding_providers
from app.services.rag._embedding_text import EMBEDDING_TEXT_VERSION, embedding_text
from app.services.rag.activity import model_call
from app.services.rag.bedrock_embedding_models import BedrockEmbeddingAnswer, BedrockEmbeddingFormat
from app.services.rag.config import RAGSettings
from app.services.rag.models import Document
from app.services.rag.vector_limits import FLOAT32_MAX, HALFVEC_MAX_COMPONENT, HNSW_MAX_VECTOR_DIM

if TYPE_CHECKING:
    from botocore.client import BaseClient

logger = logging.getLogger(__name__)

# What a keyless endpoint is sent as its bearer token. The OpenAI SDK refuses to
# build a client on an empty key and Ollama reads none, so the value only has to
# be non-empty and obviously not a secret.
_KEYLESS_PLACEHOLDER = "keyless"

# Inputs per `/embeddings` request. Ollama drops the connection somewhere
# between 320 and 384; OpenAI caps a request at 2048 inputs.
EMBED_BATCH_SIZE = 64

# How long one refused Bedrock call is repeated: at most this many attempts, none
# starting later than this after the first, with pauses that double from the first.
_REFUSED_ATTEMPTS = 4
_REFUSED_WINDOW_SECONDS = 8.0
_REFUSED_FIRST_PAUSE_SECONDS = 0.5


class EmbeddingProbeError(ExternalServiceError):
    """A test call that did not return a vector, and why, in words with no endpoint in them.

    `outcome` is one of `unreachable`, `key_refused` or `model_unknown`, and
    `rate_limited` for an embedding call that is not a probe. The SDK's own message
    is dropped: it can quote the address and the response body, and a probe's
    refusal goes back to a browser.
    """

    code = "EMBEDDING_PROBE_FAILED"

    def __init__(self, outcome: str) -> None:
        super().__init__(message=_PROBE_FAILURES[outcome], details={"outcome": outcome})
        self.outcome = outcome


class _CallRefused(EmbeddingProbeError):
    """A call refused before any work was done, so it cost nothing and may be repeated.

    Whoever stops repeating it books it, since only the last refusal is a failure.
    """


_PROBE_FAILURES = {
    "unreachable": "The embedding endpoint did not answer in time or could not be reached.",
    "key_refused": "The embedding endpoint refused the key.",
    "rate_limited": "The embedding endpoint is limiting how often it may be called.",
    "model_unknown": "The embedding endpoint does not serve that model, or did not answer with a vector.",
}


# pgvector stores IEEE-754 binary32, even though Python/JSON use binary64.
_EmbeddingNumber = Annotated[FiniteFloat, Field(ge=-FLOAT32_MAX, le=FLOAT32_MAX)]


class _EmbeddingResult(BaseModel):
    embedding: Annotated[list[_EmbeddingNumber], Field(min_length=1)]
    index: Annotated[StrictInt, Field(ge=0)] | None = None


_EMBEDDING_RESULTS = TypeAdapter(list[_EmbeddingResult])


class _EmbeddingUsage(BaseModel):
    prompt_tokens: Annotated[StrictInt, Field(ge=0)]


class _EmbeddingAnswer(BaseModel):
    data: object = None
    usage: _EmbeddingUsage | None = None


def _embedding_answer(content: bytes) -> _EmbeddingAnswer:
    try:
        return _EmbeddingAnswer.model_validate_json(content, strict=True)
    except ValidationError:
        raise ExternalServiceError(
            message="The embedding endpoint returned an invalid embeddings response.",
            details={},
        ) from None


def _embedding_vectors(data: object, *, expected: int) -> list[list[float]]:
    """Narrow an endpoint answer before it can reach pgvector or a probe token."""
    try:
        results = _EMBEDDING_RESULTS.validate_python(data, from_attributes=True, strict=True)
    except ValidationError:
        raise ExternalServiceError(
            message="The embedding endpoint returned invalid vectors. Expected nonempty finite float32 numeric arrays.",
            details={},
        ) from None
    if len(results) != expected:
        raise ExternalServiceError(
            message="The embedding endpoint returned the wrong number of vectors.",
            details={"expected": expected, "received": len(results)},
        )
    if any(
        len(result.embedding) > HNSW_MAX_VECTOR_DIM
        and any(abs(component) > HALFVEC_MAX_COMPONENT for component in result.embedding)
        for result in results
    ):
        raise ExternalServiceError(
            message="The embedding endpoint returned invalid vectors. Wide vectors must fit the half-precision index.",
            details={},
        )
    # Some existing compatible endpoints omit indices entirely. Their array order
    # remains the contract; a partially indexed answer has no unambiguous order.
    if all("index" not in result.model_fields_set for result in results):
        return [result.embedding for result in results]
    indexed: dict[int, list[float]] = {}
    for result in results:
        index = result.index
        if index is None or index >= expected or index in indexed:
            raise ExternalServiceError(
                message="The embedding endpoint returned invalid vector indices. Expected exactly one integer index for each input.",
                details={},
            )
        indexed[index] = result.embedding
    return [indexed[index] for index in range(expected)]


PROBE_TIMEOUT_SECONDS = 30.0
"""How long one test request may take."""


def _book_usage(
    model: str, prompt_tokens: int, pricing: TokenPricing | None, provider: str
) -> None:
    """Book one request's input tokens, at the connection's stated price when it has one.

    The price rides on the usage the way a model profile's does, so the ledger
    keeps the tokens and books the stated amount rather than looking one up.
    """
    usage = RequestUsage(input_tokens=prompt_tokens)
    if pricing is not None:
        usage.cost = pricing.usd_cost(usage)
        setattr(usage, "profile_priced_requests", 1)  # noqa: B010 - SDK usage counter
    record_ambient_usage(model, usage, provider=provider)


async def embed_for_probe(
    *,
    base_url: str,
    api_key: str,
    keyless: bool,
    model: str,
    text: str,
    pricing: TokenPricing | None = None,
    provider: str = "openai",
    aws_credentials: AwsCredentialsSecret | None = None,
) -> list[float]:
    """Embed one text, once, for a test, and say in an outcome why it could not.

    One request and no SDK retry: the caller counts requests, and retries once itself.
    The request is the one a real document makes - same client, same route - so a
    gateway that serves it for a test serves it for an upload.

    Raises:
        EmbeddingProbeError: `unreachable` for a connection, a timeout, a rate limit
            or any server fault; `key_refused` for a 401 or 403; `model_unknown` for
            a 400, 404 or 422, or for an answer with no vector in it.
    """
    if provider == "bedrock":
        if aws_credentials is None:
            raise EmbeddingProbeError("key_refused")
        try:
            return await run_blocking_settled(_bedrock_probe, aws_credentials, model, text)
        except EmbeddingProbeError:
            raise
        except ExternalServiceError:
            raise EmbeddingProbeError("model_unknown") from None

    client = AsyncOpenAI(
        api_key=_KEYLESS_PLACEHOLDER if keyless else api_key or _KEYLESS_PLACEHOLDER,
        base_url=base_url,
        timeout=PROBE_TIMEOUT_SECONDS,
        max_retries=0,
    )
    try:
        response = await client.embeddings.with_raw_response.create(
            model=model, input=[text], encoding_format="float"
        )
        try:
            answer = _embedding_answer(response.http_response.content)
        except ExternalServiceError:
            record_ambient_cost(model, None)
            raise
        if answer.usage is None:
            record_ambient_cost(model, None)
        else:
            _book_usage(
                model,
                answer.usage.prompt_tokens,
                pricing,
                embedding_providers.pricing_provider(provider),
            )
        return _embedding_vectors(answer.data, expected=1)[0]
    except (AuthenticationError, PermissionDeniedError) as error:
        raise _probe_failure("key_refused", error) from None
    except (NotFoundError, BadRequestError, UnprocessableEntityError) as error:
        raise _probe_failure("model_unknown", error) from None
    except (APIConnectionError, APIStatusError) as error:
        record_ambient_cost(model, None)
        raise _probe_failure("unreachable", error) from None
    except OpenAIError as error:
        record_ambient_cost(model, None)
        raise _probe_failure("model_unknown", error) from None
    except ExternalServiceError:
        logger.warning("embedding_probe_invalid_vector")
        raise EmbeddingProbeError("model_unknown") from None
    finally:
        await client.close()


def _probe_failure(outcome: str, error: Exception) -> EmbeddingProbeError:
    """The failure to raise, with only the exception's class kept for the log."""
    logger.warning("embedding_probe_failed", extra={"cause": type(error).__name__})
    return EmbeddingProbeError(outcome)


def _chunk_texts(document: Document) -> list[str]:
    """What each chunk is embedded as: a markdown chunk without its link addresses."""
    return [
        embedding_text(doc.chunk_content, EMBEDDING_TEXT_VERSION)
        if doc.dialect == "markdown"
        else doc.chunk_content
        for doc in (document.chunked_pages or [])
    ]


class BaseEmbeddingProvider(ABC):
    model: str

    @abstractmethod
    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        pass

    @abstractmethod
    def embed_document(self, document: Document) -> list[list[float]]:
        pass

    def embed_query_and_chunks(self, query: str, chunks: list[str]) -> list[list[float]]:
        return self.embed_queries([query, *chunks])

    @abstractmethod
    def warmup(self) -> None:
        """Ensures the model is loaded and ready for inference."""


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    """OpenAI embedding provider using the OpenAI API.

    Uses OpenAI's embedding models to generate text embeddings.
    """

    def __init__(
        self,
        model: str,
        api_key: str = "",
        base_url: str | None = None,
        key_origin: str | None = None,
        keyless: bool = False,
        require_usage: bool = False,
        pricing: TokenPricing | None = None,
        pricing_provider: str = "openai",
        provider: str = "openai",
    ) -> None:
        """Initialize the OpenAI embedding provider.

        Args:
            model: The OpenAI embedding model name (e.g., 'text-embedding-3-small').
            api_key: API key for `base_url`. Absent, embedding is unavailable -
                unless the endpoint is `keyless`.
            base_url: Override base URL (e.g. OpenRouter-compatible endpoint).
            key_origin: Where `api_key` came from, said in words, for the
                refusal below. A per-collection caller passes what
                `ResolvedEmbeddings.describe` built; a caller with no collection
                in hand passes nothing, and has no key either.
            keyless: The endpoint takes no credential - an Ollama server on the
                deployment's own network. The SDK still insists on a non-empty
                key, so a placeholder goes on the wire and the server ignores it.
            require_usage: The paying organization has a dollar cap, so a batch
                with no verifiable usage or price stops the job.
            pricing: The price the endpoint's connection states, used in place
                of a published one.
        """
        self.model = model
        self._api_key = api_key
        self._base_url = base_url
        self._key_origin = key_origin
        self._keyless = keyless
        self._require_usage = require_usage
        self._pricing = pricing
        self._pricing_provider = pricing_provider
        self._provider = provider
        self._client: OpenAI | None = None

    @property
    def client(self) -> OpenAI:
        """The API client, built on first use rather than in `__init__`.

        Constructing it eagerly made every RAG dependency a credential check,
        including for the half of RAG that never embeds anything: reading a
        collection's stats is one `SELECT COUNT(*)`, and on a deployment with
        no key it answered 500 with an OpenAI SDK traceback, because the client
        was built while FastAPI was still resolving dependencies.

        The key is required rather than left to the SDK's `OPENAI_API_KEY`
        fallback. That fallback could not work here - `base_url` is the
        collection's provider, so an OpenAI key would have been accepted at
        construction and rejected on the first request - and silently sending
        one vendor's credential to another is not a fallback worth keeping.

        The advice depends on who is asking. A collection has a `key_origin`
        naming it and the key it tried, and what it needs is a usable key of its
        own from its organization's vault. A caller with no collection - the
        warmup, a `rag-*` command embedding outside any collection - has no key
        to try, because there is no deployment-wide embedding credential: the
        refusal says so rather than advising a variable that does not exist.
        """
        if self._client is None:
            if self._keyless:
                self._client = OpenAI(
                    api_key=_KEYLESS_PLACEHOLDER, base_url=self._base_url, max_retries=0
                )
                return self._client
            if not self._api_key:
                details: dict[str, str] = {
                    "model": self.model,
                    "endpoint": self._base_url or "the provider's default",
                }
                if self._key_origin is None:
                    raise ConfigurationError(
                        message=(
                            "No embedding credential applies to this call: it embeds outside "
                            "any collection, and every embedding key belongs to a collection. "
                            "Embed through a knowledge base that names a vault key."
                        ),
                        details={**details, "key_origin": "none"},
                    )
                raise ConfigurationError(
                    message=(
                        f"No embedding credential is configured for {self._key_origin}, so "
                        "documents cannot be indexed or searched. Give the collection a key "
                        "for that provider from its organization's vault."
                    ),
                    details={**details, "key_origin": self._key_origin},
                )
            self._client = OpenAI(api_key=self._api_key, base_url=self._base_url, max_retries=0)
        return self._client

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """Embed `texts` in requests of at most `EMBED_BATCH_SIZE` inputs.

        A document's chunks used to go out in one request. Ollama drops the
        connection somewhere past 320 inputs and hosted APIs cap inputs per
        request, so a long document failed to index on every attempt.
        """
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            vectors.extend(self._embed_batch(texts[start : start + EMBED_BATCH_SIZE]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed one request's worth of `texts` and book its usage."""
        self._require_price()
        with model_call(
            self.model,
            self._provider,
            {"input": texts, "encoding_format": "float"},
            count=len(texts),
        ) as call:
            try:
                response = self.client.embeddings.with_raw_response.create(
                    model=self.model, input=texts, encoding_format="float"
                )
            except NotFoundError as error:
                # A 404 from `/embeddings` is about the model or the address, never
                # the key - OpenRouter's EU endpoint answers it for every model it
                # has no regional host for. Stored on the document row, the SDK's
                # class name alone sent people to check the credential.
                raise ConfigurationError(
                    message=(
                        f"The collection's embedding endpoint does not serve '{self.model}', or "
                        "is not an embeddings API. Choose a model that endpoint lists for a new "
                        "collection, or move this one to an endpoint that serves its model."
                    ),
                    details={"model": self.model},
                ) from error
            # Embedding tokens are spend like any other: booked to whichever run or
            # ingestion job is metering, priced by the same lookup as chat models.
            try:
                answer = _embedding_answer(response.http_response.content)
            except ExternalServiceError:
                record_ambient_cost(self.model, None)
                if self._require_usage:
                    raise EmbeddingBudgetError(
                        message="The embedding endpoint returned usage that cannot be verified against the paying organization's dollar budget. Known spend is partial; fix reporting before retrying.",
                        details={"model": self.model},
                    ) from None
                self._require_price()
                raise
            usage = answer.usage
            if usage is not None:
                _book_usage(self.model, usage.prompt_tokens, self._pricing, self._pricing_provider)
            else:
                record_ambient_cost(self.model, None)
                if self._require_usage:
                    raise EmbeddingBudgetError(
                        message="The embedding endpoint omitted usage required by the paying organization's dollar budget. Known spend is partial; no further batch was sent. Fix usage reporting before retrying.",
                        details={"model": self.model},
                    )
            self._require_price()
            vectors = _embedding_vectors(answer.data, expected=len(texts))
            call.response = vectors
            return vectors

    def _require_price(self) -> None:
        if self._keyless:
            return
        if (
            self._require_usage
            and price_request(
                RequestUsage(input_tokens=1),
                self.model,
                self._pricing_provider,
                custom_pricing=self._pricing,
            )
            is None
        ):
            raise EmbeddingBudgetError(
                message="The embedding model has no reviewed price, so the paying organization's dollar budget cannot be enforced. Set the endpoint's price on its connection, or choose a priced model, before indexing or searching.",
                details={"model": self.model},
            )
        _require_embedding_price(self._pricing_provider, self.model, self._pricing)

    def embed_document(self, document: Document) -> list[list[float]]:
        return self.embed_queries(_chunk_texts(document))

    def warmup(self) -> None:
        pass


def embedding_price_is_known(
    provider: str, model: str, pricing: TokenPricing | None = None
) -> bool:
    """Whether a request to `model` can be priced, at `pricing` when the connection states one."""
    if pricing is not None:
        prices: TokenPricing | None = pricing
    elif provider == "bedrock":
        if bedrock_embedding_models.request_price(model) is not None:
            return True
        prices = bedrock_embedding_models.token_pricing(model)
    else:
        prices = None
    return (
        price_request(
            RequestUsage(input_tokens=1),
            model,
            embedding_providers.pricing_provider(provider),
            custom_pricing=prices,
        )
        is not None
    )


def _require_embedding_price(
    provider: str, model: str, pricing: TokenPricing | None = None
) -> None:
    try:
        if pricing is not None:
            require_ambient_price(provider, model, custom_pricing=pricing)
        elif provider == "bedrock":
            require_ambient_price(
                provider,
                model,
                custom_pricing=bedrock_embedding_models.token_pricing(model),
                price_per_request=bedrock_embedding_models.request_price(model),
            )
        else:
            require_ambient_price(provider, model)
    except BudgetPolicyError as error:
        raise EmbeddingBudgetError(message=error.message, details=error.details) from None


def _bedrock_client(credentials: AwsCredentialsSecret) -> BaseClient:
    from boto3.session import Session
    from botocore.config import Config

    token = credentials.aws_session_token
    session = Session(
        aws_access_key_id=credentials.aws_access_key_id,
        aws_secret_access_key=credentials.aws_secret_access_key.get_secret_value(),
        aws_session_token=token.get_secret_value() if token else None,
        region_name=credentials.region_name,
    )
    return session.client(
        "bedrock-runtime",
        config=Config(
            signature_version="v4",
            ignore_configured_endpoint_urls=True,
            connect_timeout=3,
            read_timeout=PROBE_TIMEOUT_SECONDS - 3,
            retries={"total_max_attempts": 1},
        ),
    )


def _invoke_bedrock_embeddings(
    client: BaseClient,
    model: str,
    form: BedrockEmbeddingFormat,
    texts: list[str],
    *,
    index: bool,
    require_usage: bool = False,
) -> list[list[float]]:
    price_per_request = bedrock_embedding_models.request_price(model)
    try:
        response = client.invoke_model(
            modelId=model,
            contentType="application/json",
            accept="application/json",
            body=json.dumps(
                bedrock_embedding_models.request_body(form, texts, index=index)
            ).encode(),
        )
    except ClientError as error:
        code = error.response["Error"].get("Code")
        if code in {
            "AccessDeniedException",
            "ExpiredTokenException",
            "UnrecognizedClientException",
        }:
            raise _probe_failure("key_refused", error) from None
        if code in {"ResourceNotFoundException", "ValidationException"}:
            raise _probe_failure("model_unknown", error) from None
        if code in {"ThrottlingException", "TooManyRequestsException"}:
            raise _CallRefused("rate_limited") from None
        if code == "ServiceUnavailableException":
            raise _CallRefused("unreachable") from None
        record_ambient_cost(model, None)
        raise _probe_failure("unreachable", error) from None
    except EndpointConnectionError, ConnectTimeoutError:
        raise _CallRefused("unreachable") from None
    except (BotoCoreError, OSError) as error:
        record_ambient_cost(model, None)
        raise _probe_failure("unreachable", error) from None
    if price_per_request is not None:
        record_ambient_cost(model, price_per_request)
    try:
        with closing(response["body"]) as body:
            answer = BedrockEmbeddingAnswer.model_validate_json(body.read(), strict=True)
    except (BotoCoreError, OSError) as error:
        if price_per_request is None:
            record_ambient_cost(model, None)
        raise _probe_failure("unreachable", error) from None
    except ValidationError:
        if price_per_request is None:
            record_ambient_cost(model, None)
        raise ExternalServiceError(
            message="Amazon Bedrock returned an invalid embedding or token count.", details={}
        ) from None
    if price_per_request is None:
        token_header = (
            response.get("ResponseMetadata", {})
            .get("HTTPHeaders", {})
            .get("x-amzn-bedrock-input-token-count")
        )
        tokens = bedrock_embedding_models.reported_input_tokens(answer, token_header)
        if tokens is None:
            record_ambient_cost(model, None)
            if require_usage:
                raise EmbeddingBudgetError(
                    message="Amazon Bedrock omitted usage required by the organization's dollar budget.",
                    details={"model": model},
                )
        else:
            record_ambient_usage(
                model,
                RequestUsage(input_tokens=tokens),
                provider="bedrock",
                custom_pricing=bedrock_embedding_models.token_pricing(model),
            )
    try:
        vectors = answer.vectors(form)
    except ValidationError:
        raise ExternalServiceError(
            message="Amazon Bedrock returned an invalid embeddings response.", details={}
        ) from None
    return _embedding_vectors([{"embedding": vector} for vector in vectors], expected=len(texts))


def _bedrock_probe(credentials: AwsCredentialsSecret, model: str, text: str) -> list[float]:
    form = bedrock_embedding_models.embedding_format(model)
    try:
        with closing(_bedrock_client(credentials)) as client:
            return _invoke_bedrock_embeddings(client, model, form, [text], index=True)[0]
    except _CallRefused as error:
        # The probe's API has no word for a rate limit, and its caller retries itself.
        record_ambient_cost(model, None)
        raise _probe_failure("unreachable", error) from None
    except BotoCoreError as error:
        raise _probe_failure("unreachable", error) from None


class BedrockEmbeddingProvider(BaseEmbeddingProvider):
    """Run the selected model's indexing or retrieval protocol on Bedrock Runtime."""

    def __init__(
        self,
        model: str,
        credentials: AwsCredentialsSecret | None,
        key_origin: str | None,
        require_usage: bool,
    ) -> None:
        self.model = model
        self._credentials = credentials
        self._key_origin = key_origin
        self._require_usage = require_usage

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, index=False)

    def embed_query_and_chunks(self, query: str, chunks: list[str]) -> list[list[float]]:
        return self.embed_queries([query]) + self._embed(chunks, index=True)

    def _embed(self, texts: list[str], *, index: bool) -> list[list[float]]:
        if not texts:
            return []
        if self._credentials is None:
            raise ConfigurationError(
                message=(
                    f"No AWS credentials are configured for {self._key_origin or 'this call'}. "
                    "Choose Amazon Bedrock credentials from the organization's Vault."
                ),
                details={"model": self.model},
            )
        if self._require_usage and not embedding_price_is_known("bedrock", self.model):
            raise EmbeddingBudgetError(
                message="The Bedrock model has no reviewed price for the organization's dollar budget.",
                details={"model": self.model},
            )
        form = bedrock_embedding_models.embedding_format(self.model)
        vectors: list[list[float]] = []
        try:
            with closing(_bedrock_client(self._credentials)) as client:
                for start in range(0, len(texts), form.batch_size):
                    _require_embedding_price("bedrock", self.model)
                    batch = texts[start : start + form.batch_size]
                    vectors.extend(self._embed_batch(client, form, batch, index=index))
                    _require_embedding_price("bedrock", self.model)
        except BotoCoreError as error:
            raise ConfigurationError(
                message="Could not configure Amazon Bedrock. Check the region in the Vault credential.",
                details={"model": self.model},
            ) from error
        except EmbeddingProbeError as error:
            raise ExternalServiceError(
                message=f"Amazon Bedrock could not embed '{self.model}'. {error.message}",
                details={"model": self.model, "outcome": error.outcome},
            ) from None
        return vectors

    def _embed_batch(
        self, client: BaseClient, form: BedrockEmbeddingFormat, batch: list[str], *, index: bool
    ) -> list[list[float]]:
        """One batch, repeated with growing pauses while Bedrock refuses to take it.

        Repeated here rather than by botocore, which also repeats a read timeout -
        a call that may have been billed - and hides its attempts from the ledger
        and from Activity.
        """
        first = monotonic()
        pause = _REFUSED_FIRST_PAUSE_SECONDS
        attempt = 1
        while True:
            try:
                with model_call(
                    self.model,
                    "bedrock",
                    bedrock_embedding_models.request_body(form, batch, index=index),
                    count=len(batch),
                ) as call:
                    result = _invoke_bedrock_embeddings(
                        client,
                        self.model,
                        form,
                        batch,
                        index=index,
                        require_usage=self._require_usage,
                    )
                    call.response = result
                    return result
            except _CallRefused as error:
                wait = uniform(0, pause)  # noqa: S311 - spreads retries, not a secret
                if (
                    attempt == _REFUSED_ATTEMPTS
                    or monotonic() + wait - first > _REFUSED_WINDOW_SECONDS
                ):
                    record_ambient_cost(self.model, None)
                    logger.warning(
                        "bedrock_embedding_refused",
                        extra={"outcome": error.outcome, "attempts": attempt},
                    )
                    raise
            sleep(wait)
            pause *= 2
            attempt += 1

    def embed_document(self, document: Document) -> list[list[float]]:
        return self._embed(_chunk_texts(document), index=True)

    def warmup(self) -> None:
        pass


class EmbeddingService:
    def __init__(
        self,
        settings: RAGSettings,
        api_key: str | None = None,
        expected_dim: int | None = None,
        key_origin: str | None = None,
        base_url: str | None = None,
        keyless: bool = False,
        require_usage: bool = False,
        pricing: TokenPricing | None = None,
        provider: str = "openai",
        aws_credentials: AwsCredentialsSecret | None = None,
    ) -> None:
        """One model, one endpoint, one credential, one expected width.

        `api_key` is the collection's vault key, passed by the per-collection
        caller (see `embedding_resolution`); there is no deployment-wide key to
        default to, so a service built without one refuses on first use - unless
        `keyless` says the endpoint wants none, which only a per-collection
        caller resolving a keyless provider can say.
        `expected_dim` defaults to the config's derived width; a collection
        passes the width its table was actually created at, which a later
        catalog change must not overrule. `key_origin` says in words where
        `api_key` came from, so a refusal for an empty one is actionable.

        `base_url` is the collection's provider. It used to be this class's one
        hardcoded string, so every collection embedded through OpenRouter
        whatever key it had chosen: an organization's OpenAI key was sent to
        openrouter.ai, and refused there. A service with no collection has no
        endpoint either, which the empty key turns into a refusal before any
        request is built.
        """
        config = settings.embeddings_config
        self.expected_dim = expected_dim if expected_dim is not None else config.dim
        self.provider: BaseEmbeddingProvider
        if provider == "bedrock":
            self.provider = BedrockEmbeddingProvider(
                config.model, aws_credentials, key_origin, require_usage
            )
            return
        self.provider = OpenAIEmbeddingProvider(
            model=config.model,
            api_key=api_key or "",
            base_url=base_url,
            key_origin=key_origin,
            keyless=keyless,
            require_usage=require_usage,
            pricing=pricing,
            pricing_provider=embedding_providers.pricing_provider(provider),
            provider=provider,
        )

    def embed_query(self, query: str) -> list[float]:
        result = self.provider.embed_queries([query])[0]
        if len(result) != self.expected_dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {len(result)}. Check your embedding model configuration."
            )
        return result

    def embed_queries(self, queries: list[str]) -> list[list[float]]:
        return self._check_width(self.provider.embed_queries(queries))

    def embed_document(self, document: Document) -> list[list[float]]:
        return self._check_width(self.provider.embed_document(document))

    def embed_query_and_chunks(self, query: str, chunks: list[str]) -> list[list[float]]:
        return self._check_width(self.provider.embed_query_and_chunks(query, chunks))

    def _check_width(self, results: list[list[float]]) -> list[list[float]]:
        if any(len(vector) != self.expected_dim for vector in results):
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {[len(vector) for vector in results]}. Check your embedding model configuration."
            )
        return results

    def warmup(self) -> None:
        self.provider.warmup()
