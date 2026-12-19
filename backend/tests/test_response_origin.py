"""Which streamed response of a request step is the one being shown."""

from pydantic_ai import PartDeltaEvent, PartStartEvent
from pydantic_ai.messages import ModelResponseOrigin, TextPart, TextPartDelta

from app.agents.response_origin import ResponseOrigins


def _event(*, attempt: int, step: int = 1, execution: int = 1, run: str = "run") -> PartDeltaEvent:
    return PartDeltaEvent(
        index=0,
        delta=TextPartDelta(content_delta="x"),
        origin=ModelResponseOrigin(
            run_id=run, run_step=step, attempt=attempt, execution_attempt=execution
        ),
    )


def test_the_first_response_is_kept_as_it_streams():
    origins = ResponseOrigins()

    assert origins.admit(_event(attempt=1)) == "keep"
    assert origins.admit(_event(attempt=1)) == "keep"


def test_a_later_attempt_replaces_the_one_being_shown():
    origins = ResponseOrigins()
    origins.admit(_event(attempt=1))

    assert origins.admit(_event(attempt=2)) == "replaced"
    assert origins.admit(_event(attempt=2)) == "keep"


def test_a_superseded_attempt_that_keeps_sending_is_dropped_every_time():
    origins = ResponseOrigins()
    origins.admit(_event(attempt=1))
    origins.admit(_event(attempt=2))

    assert origins.admit(_event(attempt=1)) == "drop"
    assert origins.admit(_event(attempt=1)) == "drop"


def test_a_durable_re_execution_of_the_same_attempt_replaces_it_too():
    origins = ResponseOrigins()
    origins.admit(_event(attempt=1))

    assert origins.admit(_event(attempt=1, execution=2)) == "replaced"
    assert origins.admit(_event(attempt=1, execution=1)) == "drop"


def test_an_event_from_outside_a_run_has_nothing_to_compare_and_is_kept():
    origins = ResponseOrigins()
    origins.admit(_event(attempt=2))

    assert origins.admit(PartStartEvent(index=0, part=TextPart("x"))) == "keep"
    assert origins.admit(object()) == "keep"


def test_another_step_neither_replaces_nor_is_dropped():
    origins = ResponseOrigins()
    origins.admit(_event(attempt=2, step=1))

    assert origins.admit(_event(attempt=1, step=2)) == "keep"
    assert origins.admit(_event(attempt=2, step=1)) == "keep"
