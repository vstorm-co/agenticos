import { FILLABLE_COLUMN_TYPES } from "@/types/tables";
import type {
  ColumnDef,
  ColumnFill,
  ColumnFillInput,
  ColumnInput,
  ColumnTypeName,
} from "@/types/tables";

/** A column's fill as a schema change sends it back: who it runs as is the server's to set. */
export function fillInput({ configured_by: _runsAs, ...fill }: ColumnFill): ColumnFillInput {
  return fill;
}

/** The whole column list a schema change submits, every column as the table has it now. */
export function currentColumns(columns: ColumnDef[]): ColumnInput[] {
  return columns.map((column) => ({
    id: column.id,
    label: column.label,
    type: column.type,
    nullable: column.nullable,
    default: column.default,
    ...(column.document_templates !== undefined
      ? { document_templates: column.document_templates }
      : {}),
    ...(column.default_template_id !== undefined
      ? { default_template_id: column.default_template_id }
      : {}),
    options: column.options.map((option) => ({ ...option })),
    archived: column.archived,
    // What a link, lookup or rollup names goes back with every change: the
    // service refuses one sent without it.
    link_table_id: column.link_table_id ?? null,
    link_column_id: column.link_column_id ?? null,
    target_column_id: column.target_column_id ?? null,
    aggregate: column.aggregate ?? null,
    formula: column.formula ?? null,
    // Only how a number is shown, but a change that left it out would drop it.
    ...(column.prefix ? { prefix: column.prefix } : {}),
    // A change that left the agent out would stop the column being filled.
    ...(column.fill ? { fill: fillInput(column.fill) } : {}),
  }));
}

const OPTION_TYPES: ReadonlySet<ColumnTypeName> = new Set(["single_select", "multi_select"]);

/**
 * `input` as a column of `type`: a default of the old type is not one of the new,
 * and a choice's options belong only to a choice. Text becoming a choice takes
 * its options from the values it holds, on the server.
 */
export function retypeInput(input: ColumnInput, type: ColumnTypeName): ColumnInput {
  const { fill, ...rest } = input;
  return {
    ...rest,
    type,
    default: null,
    document_templates: [],
    default_template_id: null,
    options: OPTION_TYPES.has(type) ? input.options : [],
    formula: null,
    prefix: null,
    // An agent fills only a plain value: a column becoming anything else is filled by nobody.
    ...(fill && FILLABLE_COLUMN_TYPES.has(type) ? { fill } : {}),
  };
}

/** The saved columns with only the given type changes: what a preview of them reads. */
export function retypedColumns(
  columns: ColumnDef[],
  types: ReadonlyMap<string, ColumnTypeName>,
): ColumnInput[] {
  return currentColumns(columns).map((input) => {
    const type = input.id === undefined ? undefined : types.get(input.id);
    return type === undefined || type === input.type ? input : retypeInput(input, type);
  });
}
