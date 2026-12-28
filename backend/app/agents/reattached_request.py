"""What a capability adds to one request, put back when a compaction dropped it.

Core compacts after every request hook has run, so what a hook added to a message
goes when that message does. The model is the first place that sees the request as
it is sent.
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings


class ReattachingModel(WrapperModel):
    """Sends `reattach(messages)`; return it from a capability's `get_wrapper_model`."""

    def __init__(
        self, wrapped: Model, reattach: Callable[[list[ModelMessage]], list[ModelMessage]]
    ) -> None:
        super().__init__(wrapped)
        self.reattach = reattach

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        return await self.wrapped.request(
            self.reattach(messages), model_settings, model_request_parameters
        )

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with self.wrapped.request_stream(
            self.reattach(messages), model_settings, model_request_parameters, run_context
        ) as stream:
            yield stream
