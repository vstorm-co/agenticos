# table.record.exists

Reads the first record of the pinned table that matches every filter, and leaves by `yes` with its `record_id` or by `no`.

Set each filter's column and operator in `config.filters`. To read its operand
from an earlier step, bind `filters/0/value` for the first row, `filters/1/value`
for the second, and so on. A missing bound value stops the read. Filters in a
pinned Python action take literal values only.
