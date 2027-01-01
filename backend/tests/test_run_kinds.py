"""Every surface says whose work its runs are."""

import pytest

from app.db.models.agent_run import (
    CHANNEL_SURFACES,
    KIND_OF_SURFACE,
    ProactiveWork,
    RunKind,
    RunSurface,
)


def test_every_surface_has_a_kind() -> None:
    """A surface added without one would leave its runs out of what people use."""
    assert set(KIND_OF_SURFACE) == set(RunSurface)


def test_what_work_is_called_is_never_the_name_of_a_surface() -> None:
    """One filter takes either, and tells them apart by the word alone."""
    assert not {work.value for work in ProactiveWork} & {surface.value for surface in RunSurface}


@pytest.mark.parametrize("surface", sorted(CHANNEL_SURFACES))
def test_a_channel_is_a_place_people_use_agents(surface: RunSurface) -> None:
    assert KIND_OF_SURFACE[surface] is RunKind.USE
