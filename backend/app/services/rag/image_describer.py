"""LLM-based image description for RAG document processing."""

import base64
import hashlib
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.agents.capabilities.budget import record_ambient_usage
from app.agents.manifest import _settings as recorded_settings
from app.core.exceptions import ExternalServiceError
from app.services.rag._structure import alt_hint
from app.services.rag.activity import single_call
from app.services.rag.models import DESCRIPTION_MAX_CHARS

logger = logging.getLogger(__name__)

IMAGE_DESCRIPTION_PROMPT = (
    "Describe this image for a search index, so that someone who cannot see it learns"
    " everything it shows. Describe every detail you can see, and leave nothing out "
    "because it looks minor.\n"
    "1. Say what kind of image it is (photo, chart, table, diagram, schematic, "
    "screenshot, map, drawing, logo) and what it shows as a whole.\n"
    "2. Transcribe all visible text exactly as written, in its original language: "
    "titles, labels, legends, axis names and ticks, units, numbers, footnotes, codes,"
    " part numbers and the text of screenshots.\n"
    "3. For a chart or table, give every value you can read with its label and unit, "
    "then the trends, highest and lowest values it shows. Write a table row by row as"
    " column: value pairs separated by semicolons.\n"
    "4. For a diagram, schematic or flow, name every element and say how the elements"
    " connect: what leads to what, in which direction, and with which label or value.\n"
    "5. For a photo or drawing, describe the objects, people, setting, positions, "
    "colours, quantities and any visible condition or defect.\n"
    "Write only what is visible. Where something cannot be read, say so instead of "
    "guessing. Put the most important information first and keep the rest dense, "
    f"within {DESCRIPTION_MAX_CHARS:,} characters, because a longer description is cut "
    "at its end. Start directly with the "
    "description, without a preamble or a comment on image quality unless it hides "
    "content. Write plain sentences without Markdown, headings or lists: the "
    "description is stored as one line of text. Write in the language of the text in "
    "the image, or in English when it has none."
)
"""What the model is asked about each picture unless a collection says otherwise.

Exhaustive rather than brief, as a detail left out cannot be searched for; most
important first, without Markdown and within `DESCRIPTION_MAX_CHARS`, because
`_pictures.description_tag` flattens a description to one line and the indexed
text keeps the collection's chunk size of it.
"""


def hinted_prompt(prompt: str, hint: str) -> str:
    """`prompt` with the document's alternative text for the picture, as data to weigh."""
    quoted = alt_hint(hint)
    return (
        f"{prompt}\n\nThe document gives this alternative text for the picture. It was "
        "written by the document's author and may be incomplete or wrong: use it only "
        f"where the picture agrees with it.\n<alt_text>{quoted}</alt_text>"
    )


class ImageDescriptionFailed(ExternalServiceError):
    """One picture could not be described; the others are still tried."""

    message = "A picture could not be described"
    code = "IMAGE_DESCRIPTION_FAILED"


class ImageModelUnusable(ExternalServiceError):
    """The description model cannot be used at all: the document is refused, not retried."""

    message = "The image description model cannot be used"
    code = "IMAGE_MODEL_UNUSABLE"


class DescriptionDeferred(Exception):
    """Left for the index: a preview parse does not send anything to the model."""


_UNUSABLE = (ModelAuthenticationError, ModelNotFoundError, ModelQuotaExceededError)

_UNUSABLE_BECAUSE = {
    # OpenRouter answers a model with no endpoint taking images this way too, and
    # that is the likelier cause when the id was picked from the provider's list.
    "ModelNotFoundError": (
        "The image description model was not found, or does not accept images "
        "(ModelNotFoundError). Choose a model that reads images."
    ),
}
_TEMPORARY = (
    ModelRateLimitError,
    ModelUnavailableError,
    ModelServerError,
    ModelConnectionError,
    ModelRequestTimeout,
)


def _leaves(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, FallbackExceptionGroup):
        return [leaf for inner in exc.exceptions for leaf in _leaves(inner)]
    return [exc]


def _is_temporary(exc: BaseException) -> bool:
    if isinstance(exc, _TEMPORARY):
        return True
    return isinstance(exc, ModelHTTPError) and (exc.status_code == 429 or exc.status_code >= 500)


def _classify(exc: Exception) -> ImageDescriptionFailed | ImageModelUnusable:
    """Sort a model failure by what it says about the model: unusable, temporary, or this picture.

    A fallback group is read by its leaves: any unusable leaf makes the model
    unusable, else any temporary one makes it temporary. Only the exception's
    class is kept, never its text: provider messages can carry request data.
    """
    leaves = _leaves(exc)
    unusable = next((leaf for leaf in leaves if isinstance(leaf, _UNUSABLE)), None)
    if unusable is not None:
        name = type(unusable).__name__
        logger.warning("The image description model cannot be used (%s)", name)
        return ImageModelUnusable(
            message=_UNUSABLE_BECAUSE.get(
                name, f"The image description model cannot be used ({name})"
            ),
            details={"kind": name, "status": getattr(unusable, "status_code", None)},
        )
    temporary = next((leaf for leaf in leaves if _is_temporary(leaf)), None)
    kind = "temporary" if temporary is not None else "rejected"
    decisive = temporary if temporary is not None else leaves[0]
    names = sorted({type(leaf).__name__ for leaf in leaves})
    logger.warning("A picture could not be described (%s: %s)", kind, ", ".join(names))
    return ImageDescriptionFailed(
        message=f"A picture could not be described ({kind})",
        details={"kind": kind, "status": getattr(decisive, "status_code", None)},
    )


@dataclass(frozen=True)
class DescriptionKey:
    """What an answer depends on besides the picture: the model and its instructions."""

    model: str
    settings_hash: str


class DescriptionCache(Protocol):
    """Where a document's picture descriptions are kept between parses of it."""

    async def load(self, key: DescriptionKey, digests: Collection[str]) -> dict[str, str]:
        """The kept description of each picture, by the sha256 of its bytes."""

    async def save(
        self, key: DescriptionKey, found: Mapping[str, str], current: Collection[str]
    ) -> None:
        """Keep `found`, and drop whatever is kept for a picture not in `current`."""


class BaseImageDescriber(ABC):
    """Abstract base for LLM-based image description."""

    @property
    def cache_key(self) -> DescriptionKey | None:
        """What a kept answer is filed under; `None` when this describer's are not kept."""
        return None

    @abstractmethod
    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        """Generate a text description of an image."""

    async def describe_with_hint(self, image_bytes: bytes, mime_type: str, hint: str) -> str:
        """Describe an image its document gives alternative text for; by default the text is unused.

        `hint` is the document author's alternative text (a tagged PDF's `Figure`):
        a model that is asked can use it for what the picture alone does not say.
        """
        return await self.describe(image_bytes, mime_type)


class DeferredDescriber(BaseImageDescriber):
    """The model that will read a document when it is indexed, asked nothing now.

    A preview parse is the parser alone: what a model would read is found and
    marked, never sent.
    """

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        raise DescriptionDeferred


class PydanticAIImageDescriber(BaseImageDescriber):
    """Image description using Pydantic AI.

    Takes a model that has already been built - by
    :class:`app.services.ingestion_config.IngestionConfigService`, from a model
    profile whose credential was unsealed for the organization that owns the
    document. It used to take a model *name* and let Pydantic AI find a key in
    the environment, which on a deployment serving several tenants billed one
    organization's ingestion to a platform-wide key and gave the collection's
    owner no say in which model read their documents.
    """

    def __init__(
        self,
        model: Model,
        *,
        prompt: str = IMAGE_DESCRIPTION_PROMPT,
        model_settings: ModelSettings | None = None,
    ) -> None:
        self.model = model
        self.prompt = prompt
        self.model_settings = model_settings or ModelSettings()

    @property
    def cache_key(self) -> DescriptionKey:
        """The model and a hash of what it is asked and where, so a change reads nothing old.

        The endpoint is in the hash because two endpoints can serve different
        models under one name: a profile moved to another one must not be
        handed the first one's answers.
        """
        asked = json.dumps(
            {
                "prompt": self.prompt,
                "settings": self.model_settings,
                "endpoint": self.model.base_url,
            },
            sort_keys=True,
            default=str,
        )
        return DescriptionKey(
            model=f"{self.model.system}:{self.model.model_name}",
            settings_hash=hashlib.sha256(asked.encode()).hexdigest(),
        )

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        """Describe one image; an empty answer is `""`, not a failure (see `_ask`)."""
        return await self._ask(image_bytes, mime_type, self.prompt)

    async def describe_with_hint(self, image_bytes: bytes, mime_type: str, hint: str) -> str:
        """Describe one image, with the document's alternative text for it in the prompt."""
        return await self._ask(image_bytes, mime_type, hinted_prompt(self.prompt, hint))

    async def _ask(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        """Describe one image with `prompt`; an empty answer is `""`, not a failure.

        Raises:
            ImageModelUnusable: The model cannot be used at all (rejected key,
                unknown model, used-up quota): no other picture will do better.
            ImageDescriptionFailed: This picture could not be described; the
                model may still describe the next one.
            Exception: Anything that is not a model failure (a budget refusal,
                a bug) is not caught.
        """
        from pydantic_ai import Agent
        from pydantic_ai.messages import BinaryContent

        agent = Agent(self.model, model_settings=self.model_settings)
        async with single_call(
            "image_description",
            self.model.model_name,
            self.model.system,
            {
                "prompt": prompt,
                "settings": recorded_settings(self.model_settings),
                "image": f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}",
            },
        ) as call:
            try:
                result = await agent.run(
                    [
                        BinaryContent(data=image_bytes, media_type=mime_type),
                        prompt,
                    ]
                )
            except (ModelAPIError, UnexpectedModelBehavior, FallbackExceptionGroup) as exc:
                # Only the model's own failures are sorted; anything else - a budget
                # refusal, a bug of ours - is not a picture failure and fails the document.
                raise _classify(exc) from exc
            # Vision tokens are spend like any other: booked to the ingestion
            # job that is metering. This agent carries no BudgetGuard - it is
            # not a run - so its usage is reported here or nowhere, and a
            # scanned deck of a hundred slides is not a rounding error.
            record_ambient_usage(self.model.model_name, result.usage, provider=self.model.system)
            call.response = str(result.output)
        return str(result.output)
