import io
import json
from unittest.mock import patch

import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from pydantic import SecretStr

from app.agents.capabilities.budget import SpendLedger, metered_by
from app.core.secret_kinds import AwsCredentialsSecret
from app.db.vector_tables import VectorScope
from app.services.embedding_resolution import EmbeddingKeySource, ResolvedEmbeddings
from app.services.rag.embeddings import (
    EmbeddingProbeError,
    _bedrock_client,
    embed_for_probe,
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
