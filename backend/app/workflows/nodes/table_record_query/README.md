# table.record.query

Reads one page of the pinned table's records, filtered by column conditions and
sorted by `created_at` (the default when blank), `updated_at` or a sortable live column. The editor saves its ID. A unique column label also works, ignoring case.

| Port | Kind | Schema | What it carries |
|---|---|---|---|
| `in` | input | none | control flow |
| `out` | output | `TableRecordPage` | `records`, `has_more` |

A page holds at most 100 records, and `has_more` says whether more match. The
step never reads a whole large table on its own. Bind `skip` to read a later
page. The page is a list a `control.foreach` can walk.

`effect_kind="read"`, `retry_guarantee="idempotent"`.

Set each filter's column and operator in `config.filters`. To read its operand
from an earlier step, bind `filters/0/value` for the first row, `filters/1/value`
for the second, and so on. A missing bound value stops the read. Filters in a
pinned Python action take literal values only.
