"""A table's fill and import rows name themselves by their table and state in logs."""

import uuid

from app.db.models.table_column_fill import TableColumnFill
from app.db.models.table_import import TableImport


def test_a_fill_and_an_import_name_their_table_and_state() -> None:
    column, table = uuid.uuid4(), uuid.uuid4()
    fill = TableColumnFill(column_id=column, state="running")
    imported = TableImport(table_id=table, state="stored")

    assert repr(fill) == f"<TableColumnFill(column={column}, state=running)>"
    assert repr(imported) == f"<TableImport(table={table}, state=stored)>"
