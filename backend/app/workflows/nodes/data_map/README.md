# data.map

Builds a small, typed record out of earlier outputs. Bind anything to `source`,
then list the fields you want:

| Field | What it is |
|---|---|
| `target_field` | The name the value is stored under in `values` |
| `source_path` | A JMESPath expression over `{"source": ...}`, e.g. `source.payload.email` |
| `coerce_to` | `string`, `number`, `integer`, `boolean`, `json`, `file_ref` or `table_ref` |
| `default` | Used when the expression finds nothing |

A later node binds to one field by path: `values.email`.

## Ports

| Port | Kind | Schema | What it carries |
|---|---|---|---|
| `in` | input | none | control flow; `source` is bound |
| `out` | output | `DataMapOutput` | `values: dict` |

## Coercion

Coercion is lax, the way a form field is: `"42"` becomes `42`, and `"true"` or
`1` becomes `true`. A value with no reading as the declared type fails the node
with `MAPPING_COERCION_FAILED` and names the field. A node downstream never sees
a value of the wrong type. `json` keeps the value as it is.

## Expressions

Use `source.records[0].fields.number + 1` to increment a number from the first
record, or `source.records[1:]` to select the remaining records. Graph validation
checks the syntax and the list of allowed functions. See [If](../logic_if/README.md)
for arithmetic and type rules.

## Effect kind and retries

`effect_kind="pure"`, `retry_guarantee="idempotent"`.
