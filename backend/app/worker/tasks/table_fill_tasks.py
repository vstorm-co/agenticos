"""Fill a batch of an agent column's cells (#3900)."""

from app.services.virtual_tables.fills import fill_batch, settle_lost_batch
from app.worker.jobs import FillColumn


async def fill_column(payload: FillColumn) -> None:
    await fill_batch(payload)


async def settle_lost_fill(payload: FillColumn, reason: str) -> None:
    """A fill batch whose job ended for good without the handler ending it."""
    del reason
    await settle_lost_batch(payload)
