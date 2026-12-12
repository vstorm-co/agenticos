"""Fill a batch of an agent column's cells (#3900)."""

from app.services.virtual_tables.fills import fill_batch
from app.worker.jobs import FillColumn


async def fill_column(payload: FillColumn) -> None:
    await fill_batch(payload)
