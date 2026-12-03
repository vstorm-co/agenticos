"""Text request and response contracts for the Bedrock embedding catalog."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, assert_never

from pydantic import BaseModel, Field, StrictInt, TypeAdapter

from app.core.exceptions import ConfigurationError
from app.schemas.token_pricing import TokenPricing

_COHERE_V4 = "cohere.embed-v4:0"
_NOVA = "amazon.nova-2-multimodal-embeddings-v1:0"
_TITAN_MULTIMODAL = "amazon.titan-embed-image-v1"

# Text list-price estimates from AWS and Cohere. Marketplace agreements and
# AWS region can change the invoice. Media billing does not apply to this path.
_TOKEN_RATES = {
    "cohere.embed-english-v3": Decimal("0.10"),
    "cohere.embed-multilingual-v3": Decimal("0.10"),
    _COHERE_V4: Decimal("0.12"),
    _NOVA: Decimal("0.135"),
    _TITAN_MULTIMODAL: Decimal("1.00"),
}
_MARENGO_TEXT_REQUEST_USD = Decimal("0.00007")


class BedrockEmbeddingFormat(StrEnum):
    TITAN = "titan"
    COHERE = "cohere"
    NOVA = "nova"
    MARENGO_27 = "marengo_27"
    MARENGO_30 = "marengo_30"

    @property
    def batch_size(self) -> int:
        # Keep Cohere v4's total input within its request context even for long chunks.
        return 16 if self is BedrockEmbeddingFormat.COHERE else 1


_FORMATS = {
    "amazon.titan-embed-text-v1": BedrockEmbeddingFormat.TITAN,
    "amazon.titan-embed-text-v2:0": BedrockEmbeddingFormat.TITAN,
    _TITAN_MULTIMODAL: BedrockEmbeddingFormat.TITAN,
    "cohere.embed-english-v3": BedrockEmbeddingFormat.COHERE,
    "cohere.embed-multilingual-v3": BedrockEmbeddingFormat.COHERE,
    _COHERE_V4: BedrockEmbeddingFormat.COHERE,
    _NOVA: BedrockEmbeddingFormat.NOVA,
    "twelvelabs.marengo-embed-2-7-v1:0": BedrockEmbeddingFormat.MARENGO_27,
    "twelvelabs.marengo-embed-3-0-v1:0": BedrockEmbeddingFormat.MARENGO_30,
}
_GEOGRAPHIC_PREFIXES = {"eu", "us", "global"}


def foundation_model(model: str) -> str:
    """Use a profile's underlying schema and price without changing its invocation ID."""
    prefix, _, rest = model.partition(".")
    return rest if prefix in _GEOGRAPHIC_PREFIXES else model


def embedding_format(model: str) -> BedrockEmbeddingFormat:
    form = _FORMATS.get(foundation_model(model))
    if form is None:
        raise ConfigurationError(
            message="This Bedrock model has no supported embedding protocol.",
            details={"model": model},
        )
    return form


def token_pricing(model: str) -> TokenPricing | None:
    rate = _TOKEN_RATES.get(foundation_model(model))
    return TokenPricing(input=rate, output=Decimal(0)) if rate is not None else None


def request_price(model: str) -> Decimal | None:
    if _FORMATS.get(foundation_model(model)) in {
        BedrockEmbeddingFormat.MARENGO_27,
        BedrockEmbeddingFormat.MARENGO_30,
    }:
        return _MARENGO_TEXT_REQUEST_USD
    return None


def request_body(
    form: BedrockEmbeddingFormat, texts: list[str], *, index: bool
) -> dict[str, object]:
    match form:
        case BedrockEmbeddingFormat.TITAN:
            return {"inputText": texts[0]}
        case BedrockEmbeddingFormat.COHERE:
            return {
                "texts": texts,
                "input_type": "search_document" if index else "search_query",
                "truncate": "NONE",
            }
        case BedrockEmbeddingFormat.NOVA:
            return {
                "taskType": "SINGLE_EMBEDDING",
                "singleEmbeddingParams": {
                    "embeddingPurpose": "GENERIC_INDEX" if index else "TEXT_RETRIEVAL",
                    "text": {"value": texts[0], "truncationMode": "NONE"},
                },
            }
        case BedrockEmbeddingFormat.MARENGO_27:
            return {"inputType": "text", "inputText": texts[0], "textTruncate": "none"}
        case BedrockEmbeddingFormat.MARENGO_30:
            return {"inputType": "text", "text": {"inputText": texts[0]}}
    assert_never(form)


class _VectorData(BaseModel):
    embedding: object


_OBJECT_LIST = TypeAdapter(list[object])
_VECTOR_DATA_LIST = TypeAdapter(list[_VectorData])


class BedrockEmbeddingAnswer(BaseModel):
    embedding: object = None
    embeddings: object = None
    data: object = None
    input_tokens: Annotated[StrictInt, Field(ge=0)] | None = Field(
        default=None, alias="inputTextTokenCount"
    )

    def vectors(self, form: BedrockEmbeddingFormat) -> list[object]:
        match form:
            case BedrockEmbeddingFormat.TITAN | BedrockEmbeddingFormat.MARENGO_27:
                return [self.embedding]
            case BedrockEmbeddingFormat.COHERE:
                data = self.embeddings
                if isinstance(data, dict):
                    data = data.get("float")
                return _OBJECT_LIST.validate_python(data, strict=True)
            case BedrockEmbeddingFormat.NOVA:
                items = _VECTOR_DATA_LIST.validate_python(self.embeddings, strict=True)
                return [item.embedding for item in items]
            case BedrockEmbeddingFormat.MARENGO_30:
                return [_VectorData.model_validate(self.data, strict=True).embedding]
        assert_never(form)


def reported_input_tokens(answer: BedrockEmbeddingAnswer, token_header: object) -> int | None:
    if answer.input_tokens is not None:
        return answer.input_tokens
    # Botocore returns HTTP header values as strings. An absent count
    # leaves the receipt partial instead of claiming the request used zero tokens.
    if (
        isinstance(token_header, str)
        and len(token_header) <= 12
        and token_header.isascii()
        and token_header.isdecimal()
    ):
        return int(token_header)
    return None
