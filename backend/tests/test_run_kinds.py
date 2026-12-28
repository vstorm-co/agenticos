"""Every surface says whose work its runs are."""

import pytest

from app.db.models.agent_run import CHANNEL_SURFACES, KIND_OF_SURFACE, RunKind, RunSurface


def test_every_surface_has_a_kind() -> None:
    """A surface added without one would leave its runs out of what people use."""
    assert set(KIND_OF_SURFACE) == set(RunSurface)


@pytest.mark.parametrize("surface", sorted(CHANNEL_SURFACES))
def test_a_channel_is_a_place_people_use_agents(surface: RunSurface) -> None:
    assert KIND_OF_SURFACE[surface] is RunKind.USE
