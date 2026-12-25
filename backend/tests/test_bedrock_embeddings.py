import io
import json
from decimal import Decimal
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError
from botocore.response import StreamingBody
from botocore.stub import Stubber
from pydantic import SecretStr

from app.agents.capabilities.budget import SpendLedger, metered_by
from app.core.exceptions import ExternalServiceError
from app.core.secret_kinds import AwsCredentialsSecret
from app.db.vector_tables import VectorScope
from app.services.embedding_resolution import EmbeddingKeySource, ResolvedEmbeddings
from app.services.rag import bedrock_embedding_models, embedding_providers
from app.services.rag.embeddings import (
    EmbeddingProbeError,
    _bedrock_client,
    embed_for_probe,
    embedding_price_is_known,
)
from app.services.rag.vectorstore import embedder_for

MODEL = "amazon.titan-embed-text-v2:0"
CREDENTIAL = AwsCredentialsSecret(
    aws_access_key_id="test-aws-key-id",
    aws_secret_access_key=SecretStr("test-aws-secret"),
    aws_session_token=SecretStr("test-aws-session"),
    region_name="eu-central-1",
)


def _request(text: str) -> dict[str, str | bytes]:
    return {
        "modelId": MODEL,
        "contentType": "application/json",
        "accept": "application/json",
        "body": json.dumps({"inputText": text}).encode(),
    }


def test_catalog_bedrock_models_have_a_protocol_and_price():
    catalog = embedding_providers.get("bedrock")
    assert catalog is not None
    for model in catalog.models:
        assert bedrock_embedding_models.embedding_format(model.model).batch_size >= 1
        assert embedding_price_is_known("bedrock", model.model)


def test_titan_embeds_inputs_in_order_and_books_each_request(monkeypatch):
    monkeypatch.setenv("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", "https://unused.example")
    client = _bedrock_client(CREDENTIAL)
    assert client.meta.endpoint_url == "https://bedrock-runtime.eu-central-1.amazonaws.com"
    assert client.meta.config.signature_version == "v4"
    stubs = Stubber(client)
    for text, value in (("first", 0.1), ("second", 0.2)):
        payload = json.dumps({"embedding": [value] * 1024, "inputTextTokenCount": 5}).encode()
        stubs.add_response(
            "invoke_model",
            {
                "body": StreamingBody(io.BytesIO(payload), len(payload)),
                "contentType": "application/json",
            },
            _request(text),
        )
    service = embedder_for(
        "handbook",
        ResolvedEmbeddings(
            model=MODEL,
            dim=1024,
            api_key="",
            key_source=EmbeddingKeySource.ORGANIZATION,
            base_url="",
            provider="bedrock",
            vector_scope=VectorScope(tenant=None),
            aws_credentials=CREDENTIAL,
        ),
    )
    ledger = SpendLedger()
    with (
        stubs,
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
    ):
        assert service.embed_queries(["first", "second"]) == [[0.1] * 1024, [0.2] * 1024]
    stubs.assert_no_pending_responses()
    assert ledger.input_tokens == 10
    assert ledger.total_usd > 0
    assert not ledger.has_unpriced_models


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("aws_code", "outcome"),
    [("AccessDeniedException", "key_refused"), ("ResourceNotFoundException", "model_unknown")],
)
async def test_probe_classifies_bedrock_refusals_without_vendor_messages(aws_code, outcome):
    client = _bedrock_client(CREDENTIAL)
    stubs = Stubber(client)
    stubs.add_client_error(
        "invoke_model",
        service_error_code=aws_code,
        service_message="AWS response body",
        expected_params=_request("probe"),
    )
    with (
        stubs,
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        pytest.raises(EmbeddingProbeError) as refusal,
    ):
        await embed_for_probe(
            base_url="",
            api_key="",
            keyless=False,
            model=MODEL,
            text="probe",
            provider="bedrock",
            aws_credentials=CREDENTIAL,
        )
    assert refusal.value.outcome == outcome
    assert "AWS response body" not in refusal.value.message
    stubs.assert_no_pending_responses()


def _stub_embeddings(stubs, model, body, payload, *, tokens="10"):
    encoded = json.dumps(payload).encode()
    stubs.add_response(
        "invoke_model",
        {
            "body": StreamingBody(io.BytesIO(encoded), len(encoded)),
            "contentType": "application/json",
            "ResponseMetadata": {
                "HTTPHeaders": {}
                if tokens is None
                else {"x-amzn-bedrock-input-token-count": tokens}
            },
        },
        {
            "modelId": model,
            "contentType": "application/json",
            "accept": "application/json",
            "body": json.dumps(body).encode(),
        },
    )


def _bedrock_service(model, *, require_usage=False):
    from app.services.rag.config import EMBEDDING_DIMENSIONS

    return embedder_for(
        "handbook",
        ResolvedEmbeddings(
            model=model,
            dim=EMBEDDING_DIMENSIONS[model],
            api_key="",
            key_source=EmbeddingKeySource.ORGANIZATION,
            base_url="",
            provider="bedrock",
            vector_scope=VectorScope(tenant=None),
            require_usage=require_usage,
            aws_credentials=CREDENTIAL,
        ),
    )


def test_cohere_batches_documents_and_queries_in_their_own_modes():
    model = "eu.cohere.embed-v4:0"
    query_vector, doc_vector = [0.1] * 1536, [0.2] * 1536
    client = _bedrock_client(CREDENTIAL)
    stubs = Stubber(client)
    _stub_embeddings(
        stubs,
        model,
        {"texts": ["question"], "input_type": "search_query", "truncate": "NONE"},
        {"embeddings": [query_vector]},
    )
    _stub_embeddings(
        stubs,
        model,
        {"texts": ["doc 1", "doc 2"], "input_type": "search_document", "truncate": "NONE"},
        {"embeddings": {"float": [doc_vector, query_vector]}},
    )
    ledger = SpendLedger()
    with (
        stubs,
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
    ):
        assert _bedrock_service(model, require_usage=True).embed_query_and_chunks(
            "question", ["doc 1", "doc 2"]
        ) == [query_vector, doc_vector, query_vector]
    stubs.assert_no_pending_responses()
    assert ledger.input_tokens == 20
    assert ledger.total_usd == Decimal("0.0000024")


@pytest.mark.anyio
async def test_cohere_probe_embeds_in_document_mode():
    model = "cohere.embed-multilingual-v3"
    vector = [0.1] * 1024
    client = _bedrock_client(CREDENTIAL)
    stubs = Stubber(client)
    _stub_embeddings(
        stubs,
        model,
        {"texts": ["probe"], "input_type": "search_document", "truncate": "NONE"},
        {"embeddings": [vector]},
    )
    with stubs, patch("app.services.rag.embeddings._bedrock_client", return_value=client):
        result = await embed_for_probe(
            base_url="",
            api_key="",
            keyless=False,
            model=model,
            text="probe",
            provider="bedrock",
            aws_credentials=CREDENTIAL,
        )
    stubs.assert_no_pending_responses()
    assert result == vector


@pytest.mark.parametrize(
    ("model", "width", "body", "answer"),
    [
        (
            "amazon.titan-embed-image-v1",
            1024,
            {"inputText": "query"},
            lambda vector: {"embedding": vector, "inputTextTokenCount": 10},
        ),
        (
            "amazon.nova-2-multimodal-embeddings-v1:0",
            3072,
            {
                "taskType": "SINGLE_EMBEDDING",
                "singleEmbeddingParams": {
                    "embeddingPurpose": "TEXT_RETRIEVAL",
                    "text": {"value": "query", "truncationMode": "NONE"},
                },
            },
            lambda vector: {"embeddings": [{"embedding": vector, "embeddingType": "TEXT"}]},
        ),
        (
            "eu.twelvelabs.marengo-embed-2-7-v1:0",
            1024,
            {"inputType": "text", "inputText": "query", "textTruncate": "none"},
            lambda vector: {"embedding": vector},
        ),
        (
            "twelvelabs.marengo-embed-3-0-v1:0",
            512,
            {"inputType": "text", "text": {"inputText": "query"}},
            lambda vector: {"data": {"embedding": vector}},
        ),
    ],
)
def test_bedrock_text_embedding_formats_have_valid_vectors_and_priced_usage(
    model, width, body, answer
):
    from app.agents.capabilities.budget import BudgetGuard, BudgetScope, SpendLimit, guarded_by

    vector = [0.1] * width
    client = _bedrock_client(CREDENTIAL)
    stubs = Stubber(client)
    _stub_embeddings(stubs, model, body, answer(vector))
    ledger = SpendLedger()
    guard = BudgetGuard(
        ledger=ledger, limits=[SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal(1))]
    )
    with (
        stubs,
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
        guarded_by(guard),
    ):
        assert _bedrock_service(model, require_usage=True).embed_query("query") == vector
    stubs.assert_no_pending_responses()
    if "marengo" in model:
        assert ledger.input_tokens == 0
        assert ledger.total_usd == Decimal("0.00007")
    else:
        assert ledger.input_tokens == 10
        assert ledger.total_usd > 0
    assert not ledger.has_unpriced_models


def test_missing_bedrock_token_header_stops_a_capped_organization():
    from app.core.exceptions import EmbeddingBudgetError

    model = "cohere.embed-english-v3"
    client = _bedrock_client(CREDENTIAL)
    stubs = Stubber(client)
    _stub_embeddings(
        stubs,
        model,
        {"texts": ["query"], "input_type": "search_query", "truncate": "NONE"},
        {"embeddings": [[0.1] * 1024]},
        tokens=None,
    )
    ledger = SpendLedger()
    with (
        stubs,
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
        pytest.raises(EmbeddingBudgetError, match="omitted usage"),
    ):
        _bedrock_service(model, require_usage=True).embed_query("query")
    assert ledger.has_unpriced_models


class _ScriptedBedrock:
    """A client that answers each call with the next step: an exception to raise, or a vector."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = 0

    def invoke_model(self, **_request):
        self.calls += 1
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        payload = json.dumps({"embedding": step, "inputTextTokenCount": 5}).encode()
        return {"body": StreamingBody(io.BytesIO(payload), len(payload)), "ResponseMetadata": {}}

    def close(self):
        pass


def _refusal(code):
    return ClientError({"Error": {"Code": code, "Message": "AWS response body"}}, "InvokeModel")


@pytest.fixture
def pauses(monkeypatch):
    """Record the pauses instead of taking them, at their longest, on a clock they move."""
    taken: list[float] = []
    now = [100.0]

    def pause(seconds):
        taken.append(seconds)
        now[0] += seconds

    monkeypatch.setattr("app.services.rag.embeddings.sleep", pause)
    monkeypatch.setattr("app.services.rag.embeddings.monotonic", lambda: now[0])
    monkeypatch.setattr("app.services.rag.embeddings.uniform", lambda _low, high: high)
    return taken


def _embed_with(client, *, require_usage=False):
    ledger = SpendLedger()
    with (
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
    ):
        try:
            return _bedrock_service(MODEL, require_usage=require_usage).embed_queries(["q"]), ledger
        except ExternalServiceError as error:
            return error, ledger


def test_a_throttled_call_is_retried_and_answers(pauses):
    throttled = [_refusal("ThrottlingException"), _refusal("TooManyRequestsException")]
    client = _ScriptedBedrock(*throttled, [0.1] * 1024)
    vectors, ledger = _embed_with(client)
    assert vectors == [[0.1] * 1024]
    assert client.calls == 3
    assert pauses == [0.5, 1.0]
    assert ledger.input_tokens == 5


def test_a_call_that_stays_throttled_says_rate_limited(pauses):
    client = _ScriptedBedrock(*[_refusal("ThrottlingException")] * 9)
    error, ledger = _embed_with(client)
    assert client.calls == 4
    assert error.details["outcome"] == "rate_limited"
    assert "AWS response body" not in error.message
    assert ledger.has_unpriced_models


@pytest.mark.parametrize(
    "refused",
    [
        _refusal("ServiceUnavailableException"),
        ConnectTimeoutError(endpoint_url="https://bedrock.example"),
    ],
)
def test_a_503_then_an_answer_passes_under_a_dollar_cap(pauses, refused):
    client = _ScriptedBedrock(refused, [0.1] * 1024)
    vectors, ledger = _embed_with(client, require_usage=True)
    assert vectors == [[0.1] * 1024]
    assert not ledger.has_unpriced_models


@pytest.mark.parametrize(
    "failure",
    [
        ReadTimeoutError(endpoint_url="https://bedrock.example"),
        _refusal("InternalServerException"),
    ],
)
def test_a_read_timeout_or_500_is_not_retried(pauses, failure):
    client = _ScriptedBedrock(failure, [0.1] * 1024)
    error, ledger = _embed_with(client)
    assert client.calls == 1
    assert error.details["outcome"] == "unreachable"
    assert ledger.has_unpriced_models


def test_a_refused_key_is_not_retried(pauses):
    client = _ScriptedBedrock(_refusal("AccessDeniedException"), [0.1] * 1024)
    error, _ = _embed_with(client)
    assert client.calls == 1
    assert error.details["outcome"] == "key_refused"


def test_no_attempt_starts_after_eight_seconds(pauses, monkeypatch):
    """A connection that takes seconds to fail spends the time the pauses would have."""
    client = _ScriptedBedrock(*[ConnectTimeoutError(endpoint_url="https://b.example")] * 9)
    now = [0.0]
    started = []
    invoke = client.invoke_model

    def slow(**request):
        started.append(now[0])
        now[0] += 3.0
        return invoke(**request)

    client.invoke_model = slow
    monkeypatch.setattr("app.services.rag.embeddings.monotonic", lambda: now[0])
    monkeypatch.setattr(
        "app.services.rag.embeddings.sleep", lambda seconds: now.__setitem__(0, now[0] + seconds)
    )
    error, _ = _embed_with(client)
    assert started == [0.0, 3.5, 7.5]
    assert error.details["outcome"] == "unreachable"


@pytest.mark.anyio
async def test_the_probe_still_makes_one_request(pauses):
    client = _ScriptedBedrock(_refusal("ThrottlingException"), [0.1] * 1024)
    ledger = SpendLedger()
    with (
        patch("app.services.rag.embeddings._bedrock_client", return_value=client),
        metered_by(ledger),
        pytest.raises(EmbeddingProbeError) as refusal,
    ):
        await embed_for_probe(
            base_url="",
            api_key="",
            keyless=False,
            model=MODEL,
            text="probe",
            provider="bedrock",
            aws_credentials=CREDENTIAL,
        )
    assert client.calls == 1
    assert refusal.value.outcome == "unreachable"
    assert ledger.has_unpriced_models
