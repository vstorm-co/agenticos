"""The one sentence a stored failure may hold, for exceptions it may not.

`run_failure_summary` began life in `app.services.agent_runner` (#676), which put
it out of the capability layer's reach - and a delegated run's row is composed
there, from the handle the subagents library settles. It lives here so both
layers write the same sentence for the same failure (#699).
"""

from pydantic import ValidationError
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)

from app.agents.proxy_block import ProxyBlock, proxy_block
from app.core.exceptions import AppException

# How often the model may be sent back to fix an answer that does not fit the
# spec's `output_schema` before the run fails on it.
OUTPUT_RETRIES = 2


SCHEMA_MISMATCH = "The answer did not match its output schema"
"""The stored diagnosis of an answer `StructuredDict(validate=True)` refused.

The validator's own message quotes the answer's values, and a run's error is
read by everyone who reads runs, so only this sentence is stored."""


def output_failure(cause: BaseException | None) -> str | None:
    """Why a run spent its output retries, or `None` for any other failure.

    Pydantic AI raises the same `UnexpectedModelBehavior` for every way out of
    the budget, so its message is matched against the pinned SDK's. A schema
    refusal anywhere in its causes says so, never with the answer; with none,
    the model kept answering in the wrong form - prose where an object was asked
    for, or JSON that is not one.
    """
    if not isinstance(cause, UnexpectedModelBehavior) or str(cause) != (
        f"Exceeded maximum output retries ({OUTPUT_RETRIES})"
    ):
        return None
    nested = cause.__cause__
    while nested is not None:
        if isinstance(nested, ValidationError) and any(
            error["type"] == "json_schema_mismatch"
            for error in nested.errors(include_url=False, include_input=False)
        ):
            return SCHEMA_MISMATCH
        nested = nested.__cause__
    return f"The model did not give its answer in the form asked for after {OUTPUT_RETRIES} retries"


# Stored on `agent_runs.error` and rendered in run history, so it is a
# controlled sentence about the run, never anything a process wrote on the way
# down (the log carries nothing extra either - the process that knew more died).
REAPED_ERROR = (
    "The process running this run died before recording an outcome; ended by the stale-run sweep."
)

ASK_ALL_OWNER_LOST_CONFIGURATION = "ask_all_owner_lost_configuration"
"""A parked run's `error` once its ask-all continuation was refused: the person who
turned asking about every tool on may no longer view the agent's configuration.
A code, not a sentence - readers translate it, and the run is waiting, not failed."""

_STILL_WAITING = frozenset({ASK_ALL_OWNER_LOST_CONFIGURATION})


def still_waiting_reason(status: str, error: str | None) -> str | None:
    """Why a run waiting for approval did not continue once decided, as a code, or `None`."""
    return error if status == "awaiting_approval" and error in _STILL_WAITING else None


def recorded_failure(status: str, error: str | None) -> str | None:
    """`error` as a failure explanation: `None` when it only says why a run still waits."""
    return None if still_waiting_reason(status, error) else error


CONTENT_FILTER_SUMMARY = (
    "The model provider blocked this response with its content filter. "
    "The run stopped without a final answer."
)


FILTERED_PREFIX = "A network filter in front of the model provider refused the request"
"""How every filtered-request summary starts, so a stored one is recognised by prefix."""


def filtered_request_summary(block: ProxyBlock) -> str:
    """The stored sentence for a request a filter in front of the provider refused.

    Not a credential problem, which is what the 403 used to be reported as: the
    filter matched something the conversation carries, and the same request is
    refused every time it is sent. The Ray ID is sixteen hex digits by
    construction (`proxy_block`), so storing it publishes nothing of the page.
    """
    reference = f", Cloudflare Ray ID {block.ray_id}" if block.ray_id else ""
    return (
        f"{FILTERED_PREFIX} (HTTP {block.status_code}{reference}). The API key is not the "
        "problem: the filter matched something this conversation sends, such as a shell "
        "command or code. Ask whoever runs the model endpoint to exempt its API from the "
        "filter; until then, rephrase the latest message."
    )


def stored_failure_summary(error: str | None) -> str | None:
    """Recognize controlled provider refusals without publishing arbitrary historical errors.

    Older runs stored this provider refusal under its exception class. Other
    stored messages may predate redaction; shared transcripts get a generic
    failure state rather than copying an unknown error into another audience.
    """
    if error == REAPED_ERROR:
        return "The server lost contact with the running agent before it recorded an outcome. Check for changes before retrying."
    if error == CONTENT_FILTER_SUMMARY or (
        error is not None and error.startswith("The run did not finish (ContentFilterError) -")
    ):
        return CONTENT_FILTER_SUMMARY
    if error is not None and error.startswith(FILTERED_PREFIX):
        return error
    return None


def run_failure_summary(exc: BaseException) -> str:
    """The sentence a failed run may store, for an exception it may not.

    `agent_runs.error` used to hold `str(exc)` of whatever came out of the run.
    It is a stored column on `AgentRunRead`, rendered in run history to every
    member who can read it, and what raises there is a model client with `httpx`
    underneath - so that routinely meant an endpoint, an internal host, or a URL
    with a key still in its query string, sitting in a row somebody opens weeks
    later. Same rule as #342 in an HTTP body, #423 in the ingestion columns and
    #659 in the chat frame, with the longest life of the four (#676). A
    delegated run's row takes it through `TaskHandle.exception`, which is why
    the parameter is `BaseException` - that is what the library's retry
    callback receives (#699).

    Ours is kept whole. An `AppException` raised inside the run is written in
    this repository, and its message is the most useful thing an operator can be
    shown - "No model profile is configured for this agent" beats any sentence
    composed here. (The one place that folds a foreign `__str__` into an
    `AppException` is `sandbox_workspace._reason`, deliberately and for a route's
    answer; it runs in a route service, outside every run a caller settles.)
    `BudgetExceeded` must not reach this function - each caller catches or
    filters it first, because its ceiling sentence is the point of it.

    Anything else is a foreign `__str__` and only its *type* is safe to store,
    plus the status code when a provider answered one. That code is what keeps
    the failures a person can act on themselves actionable - 401 a credential,
    404 a model the profile names and the provider does not have, 429 a rate
    limit, 400 a request the model refused - where a bare class name would make
    all four `ModelHTTPError`. An `int` has never carried a URL. A 402 has a
    sentence of its own, because the generic advice to retry is wrong for it.

    A group is unwrapped to its first leaf first, the same unwrapping
    `failure_summary` and `probe_error_message` do. MCP toolsets and delegated
    runs sit on anyio task groups, so their failures arrive as an
    `ExceptionGroup` whose own name diagnoses nothing at all - which would spend
    the status code above on the failures most likely to carry one.
    """
    cause: BaseException = exc
    while isinstance(cause, BaseExceptionGroup):
        cause = cause.exceptions[0]
    if isinstance(cause, AppException):
        return str(cause)
    if isinstance(cause, ContentFilterError):
        return CONTENT_FILTER_SUMMARY
    if (spent := output_failure(cause)) is not None:
        return f"{spent}. The run stopped without an answer."
    diagnosis = type(cause).__name__
    if isinstance(cause, UsageLimitExceeded):
        # Not a fault to retry: the same task stops at the same limit again.
        return (
            "The run stopped at its step limit (UsageLimitExceeded). Raise `max_steps` "
            "in the agent's spec, or split the task into smaller requests."
        )
    if (block := proxy_block(cause)) is not None:
        return filtered_request_summary(block)
    if isinstance(cause, ModelHTTPError):
        if cause.status_code == 402:
            # "Retry it" is the wrong advice here: the account behind the model
            # profile cannot pay for the request, and a retry of the same
            # request is refused the same way until somebody adds credit.
            return (
                "The model provider refused the request for want of credit (HTTP 402). "
                "Add credit to the provider account behind the agent's model profile, or "
                "raise that API key's spending limit - a gateway such as OpenRouter caps "
                "each key on its own. A new conversation also carries less history."
            )
        diagnosis = f"{diagnosis}, HTTP {cause.status_code}"
        if cause.status_code == 404:
            return (
                f"The run did not finish ({diagnosis}) - check the answering agent's model "
                "profile and provider endpoint, or select an available model before retrying."
            )
    return (
        f"The run did not finish ({diagnosis}) - retry it, and check the agent's model "
        "profile if it keeps failing. The server log has the full error."
    )
