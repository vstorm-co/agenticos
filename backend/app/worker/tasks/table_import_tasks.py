"""Import a CSV file into a table in the background, and sweep the imports left behind."""

from app.services.virtual_tables.imports import import_file, sweep_imports
from app.worker.jobs import ImportTableFile


async def import_table_file(payload: ImportTableFile) -> None:
    await import_file(payload)


async def sweep_table_imports() -> None:
    await sweep_imports()
