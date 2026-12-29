import type { ResourceIconName } from "@/types/resource-icons";
/**
 * Types for Virtual Tables, mirroring `backend/app/schemas/virtual_table.py`
 * and `backend/app/schemas/table_view.py`.
 */

/** Every column type, in the order a column type picker lists them. */
export const COLUMN_TYPES = [
  "text",
  "long_text",
  "rich_text",
  "email",
  "url",
  "phone",
  "number",
  "integer",
  "rating",
  "boolean",
  "date",
  "datetime",
  "single_select",
  "multi_select",
  "user",
  "multi_user",
  "agent",
  "multi_agent",
  "link",
  "lookup",
  "rollup",
  "formula",
  "autonumber",
] as const;

export type ColumnTypeName = (typeof COLUMN_TYPES)[number];

/** The highest rating a `rating` column holds; `MAX_RATING` in the service. */
export const MAX_RATING = 5;

/** Types that name another table's records, or read through such a link. */
export const REFERENCE_TYPES: ReadonlySet<ColumnTypeName> = new Set(["link", "lookup", "rollup"]);

/** Types worked out when a record is read: never written, filtered or sorted by. */
/** The longest table or column name; `Label` in the service's schema. */
export const MAX_TABLE_LABEL = 64;

export const COMPUTED_TYPES: ReadonlySet<ColumnTypeName> = new Set(["lookup", "rollup", "formula"]);

/** Types no write names: worked out when read, or numbered by the table; `READ_ONLY_TYPES`. */
export const READ_ONLY_TYPES: ReadonlySet<ColumnTypeName> = new Set([
  ...COMPUTED_TYPES,
  "autonumber",
]);

/** Types the service cannot sort by. */
export const UNSORTABLE_TYPES: ReadonlySet<ColumnTypeName> = new Set([
  "multi_select",
  "user",
  "multi_user",
  "agent",
  "multi_agent",
  "link",
  "lookup",
  "rollup",
  "formula",
]);

/** What a rollup column makes of the values it reads; `Aggregate` in the service. */
export const AGGREGATES = ["count", "sum", "avg", "min", "max"] as const;
export type Aggregate = (typeof AGGREGATES)[number];

/**
 * What a column of each type may become - every value is rewritten to it, and a
 * change some value does not survive is refused. Mirrors `CONVERSIONS` in
 * `backend/app/services/virtual_tables/conversions.py`.
 */
export const COLUMN_CONVERSIONS: Record<ColumnTypeName, readonly ColumnTypeName[]> = {
  text: [
    "long_text",
    "rich_text",
    "email",
    "url",
    "phone",
    "number",
    "integer",
    "rating",
    "boolean",
    "date",
    "datetime",
    "single_select",
  ],
  rich_text: ["text", "long_text"],
  long_text: [
    "rich_text",
    "text",
    "email",
    "url",
    "phone",
    "number",
    "integer",
    "boolean",
    "date",
    "datetime",
  ],
  email: ["text", "long_text"],
  url: ["text", "long_text"],
  phone: ["text", "long_text"],
  number: ["text", "long_text", "integer", "rating"],
  integer: ["text", "long_text", "number", "rating"],
  rating: ["text", "long_text", "number", "integer"],
  boolean: ["text", "long_text"],
  date: ["text", "long_text", "datetime"],
  datetime: ["text", "long_text", "date"],
  single_select: ["text", "long_text", "multi_select"],
  multi_select: ["text", "long_text", "single_select"],
  user: ["multi_user"],
  multi_user: ["user"],
  agent: ["multi_agent"],
  multi_agent: ["agent"],
  link: [],
  lookup: [],
  rollup: [],
  formula: [],
  autonumber: ["text", "long_text", "number", "integer"],
};

export type FilterOp =
  "eq" | "ne" | "lt" | "lte" | "gt" | "gte" | "contains" | "starts_with" | "in" | "is_null";

type SortDirection = "asc" | "desc";

export type TableVisibility = "private" | "team" | "org";

/** What one cell can hold. A select column stores option ids, a multi-select a list of them. */
export type CellValue = string | number | boolean | string[] | null;

type FilterValue = CellValue | CellValue[];

export type OptionColor = "gray" | "blue" | "green" | "yellow" | "purple" | "red";

export interface OptionDef {
  id: string;
  label: string;
  color?: OptionColor | null;
  archived: boolean;
}

export type SystemColumnKey = "created_at" | "updated_at" | "created_by" | "updated_by";

export interface DocumentTemplate {
  id: string;
  name: string;
  body: string;
}

export const PRINCIPAL_COLUMN_TYPES: ReadonlySet<ColumnTypeName> = new Set([
  "user",
  "multi_user",
  "agent",
  "multi_agent",
]);

/** The column types an agent can fill: one plain value a model can be asked for. */
export const FILLABLE_COLUMN_TYPES: ReadonlySet<ColumnTypeName> = new Set([
  "text",
  "long_text",
  "number",
  "integer",
  "rating",
  "single_select",
  "date",
  "url",
]);

/** An agent that fills a column's cells, and when (#3900). */
export interface ColumnFillInput {
  agent_id: string;
  instruction: string;
  /** The record's columns the agent is given, by id. */
  reads: string[];
  when_added?: boolean;
  when_inputs_change?: boolean;
  review_when_unsure?: boolean;
}

export interface ColumnFill extends Required<ColumnFillInput> {
  /** Read-only: whoever last changed its settings. A fill runs as whoever wants it. */
  configured_by: string | null;
}

export interface ColumnDef {
  document_templates?: DocumentTemplate[];
  default_template_id?: string | null;
  /** A console projection of immutable record metadata, not a schema column. */
  system?: SystemColumnKey;
  id: string;
  label: string;
  type: ColumnTypeName;
  /**
   * Counts changes to what the column's values mean - its type, a formula, what a
   * link, lookup or rollup reads, its options. Read-only; absent on older payloads.
   */
  revision?: number;
  nullable: boolean;
  default: CellValue;
  options: OptionDef[];
  archived: boolean;
  /** A link column: the table whose records it links to. */
  link_table_id?: string | null;
  /** A lookup or rollup: the link column of this table it reads through. */
  link_column_id?: string | null;
  /** A lookup or rollup: the linked table's column it reads; none for a count. */
  target_column_id?: string | null;
  /** A rollup: what it makes of the values it reads. */
  aggregate?: Aggregate | null;
  /** A formula column: an expression over the record's columns, each `{Label}`. */
  formula?: string | null;
  /** An automatic number column: the letters shown before each number, `AOS` in `AOS-431`. */
  prefix?: string | null;
  /** An agent that fills the column's cells; absent on every other column. */
  fill?: ColumnFill | null;
}

/** A column as the client submits it on a schema change - no id for a new one. */
export interface ColumnInput {
  document_templates?: DocumentTemplate[];
  default_template_id?: string | null;
  id?: string;
  label: string;
  type: ColumnTypeName;
  nullable?: boolean;
  default?: CellValue;
  options?: { id?: string; label: string; color?: OptionColor | null; archived?: boolean }[];
  archived?: boolean;
  /** A link column: the table whose records it links to. */
  link_table_id?: string | null;
  /** A lookup or rollup: the link column of this table it reads through. */
  link_column_id?: string | null;
  /** A lookup or rollup: the linked table's column it reads; none for a count. */
  target_column_id?: string | null;
  /** A rollup: what it makes of the values it reads. */
  aggregate?: Aggregate | null;
  /** A formula column: an expression over the record's columns, each `{Label}`. */
  formula?: string | null;
  /** An automatic number column: the letters shown before each number, `AOS` in `AOS-431`. */
  prefix?: string | null;
  fill?: ColumnFillInput | null;
}

export interface TableSummary {
  icon?: ResourceIconName | null;
  default_view_id?: string | null;
  id: string;
  name: string;
  description: string | null;
  visibility: TableVisibility;
  owner_user_id: string | null;
  schema_version: number;
  archived_at: string | null;
  created_at: string;
  updated_at: string | null;
  /**
   * Whether this caller may edit this table - role scope or an explicit grant,
   * resolved server-side so a catalog row never shows a control the write
   * would refuse. Hides controls; the backend re-checks on every write.
   */
  can_edit: boolean;
}

/** One version of a table's schema, as `GET /tables/{id}/schema-versions` lists it. */
export interface SchemaVersionRead {
  version: number;
  columns: ColumnDef[];
  created_by: string | null;
  created_at: string;
}

export interface TableRead extends TableSummary {
  columns: ColumnDef[];
  /**
   * Whether the table is archived and this caller may restore it. `can_edit` is
   * false on an archived table, since no write to one succeeds.
   */
  can_restore: boolean;
  /**
   * Whether this caller may rename the table, change its columns or default view, or
   * archive it. The same as `can_edit` except on a task board, where its audience edits
   * tasks and only an administrator or the leader of its scope changes the board.
   */
  can_manage: boolean;
}

/** The tabs of the Tables home. Mirrors `TableScope`. */
export type TableScope = "mine" | "organization" | "agents" | "projects" | "shared";
export const TABLE_SCOPES: readonly TableScope[] = [
  "mine",
  "organization",
  "agents",
  "projects",
  "shared",
];

/** What a table belongs to, as the Tables home names it. Mirrors `TableBelonging`. */
export interface TableBelonging {
  kind: "me" | "person" | "organization" | "group" | "agent" | "project" | "room";
  id: string | null;
  name: string | null;
}

/** The latest write to one of a table's records. Mirrors `TableLastChange`. */
export interface TableLastChange {
  at: string;
  source: RecordSource | null;
}

/** The first columns and newest records of a table, as text. Mirrors `TablePreview`. */
export interface TablePreview {
  columns: { label: string; type: ColumnTypeName }[];
  /** One list per record, in column order; a choice carries its label and colour. */
  rows: { text: string | null; color: OptionColor | null; choice: number | null }[][];
}

/** A table as the catalog lists it: how much it holds. Mirrors `TableListItem`. */
export interface TableListItem extends TableSummary {
  record_count: number;
  /** Live columns of its current schema. */
  column_count: number;
  belongs_to: TableBelonging;
  /** The kinds of the views the caller can open on it: shared ones and their own. */
  view_kinds: ViewKind[];
  last_change: TableLastChange | null;
  /** Only when the list was asked for previews; null for a table with nothing to read as text. */
  preview?: TablePreview | null;
}

export type TableScopeCounts = Record<TableScope, number>;

export interface TableList {
  items: TableListItem[];
  total: number;
  /** Counts per tab, over the same search and archive filter as `items`. */
  scopes: TableScopeCounts;
}

export type TableTemplateId = "note" | "calendar" | "roadmap" | "crm" | "meeting_notes" | "sprint";

/** What a table template makes. Mirrors `TableTemplateRead`. */
export interface TableTemplate {
  id: TableTemplateId;
  columns: { label: string; type: ColumnTypeName }[];
  /** Its views' kinds, the default first. */
  view_kinds: ViewKind[];
  /** A second table it makes first, named after the new one: the sprint template's sprints. */
  companion?: {
    name_suffix: string;
    columns: { label: string; type: ColumnTypeName }[];
    view_kinds: ViewKind[];
  } | null;
}

export interface TableCreate {
  name: string;
  description?: string | null;
  visibility?: TableVisibility;
  /** Shared with each as it is created, which makes it private (#2072). */
  group_ids?: string[];
  user_ids?: string[];
  columns?: ColumnInput[];
  /** Start from a template: it supplies the columns and the shared views. */
  template?: TableTemplateId;
  /** The name of the second table a template makes, such as the sprint template's sprints. */
  companion_name?: string;
}

export interface TableUpdate {
  icon?: ResourceIconName | null;
  default_view_id?: string | null;
  name?: string;
  description?: string | null;
  visibility?: TableVisibility;
}

export interface SchemaUpdate {
  expected_version: number;
  columns: ColumnInput[];
  /** Columns changing type whose values that do not convert are emptied, kept in history. */
  clear_unconvertible?: string[];
  /** The IANA zone a date and time is read in when its column becomes a date. */
  time_zone?: string;
  /**
   * The preview's `losses` of each column in `clear_unconvertible`: the change is
   * refused if the values it would empty are no longer exactly those.
   */
  expected_losses?: Record<string, string>;
}

export interface ConversionExample {
  before: string;
  /** Empty when the cell is emptied; `null` when the value cannot convert. */
  after: string | null;
}

/** What changing one column's type would do to the values it holds. */
export interface TypeChangePreview {
  column_id: string;
  label: string;
  from_type: ColumnTypeName;
  to_type: ColumnTypeName;
  unchanged: number;
  rewritten: number;
  unconvertible: number;
  /** False for a required column, which cannot be emptied. */
  can_clear: boolean;
  /** A digest of exactly which values would be emptied; sent back to empty them. */
  losses: string;
  examples: ConversionExample[];
}

export interface SchemaPreview {
  columns: TypeChangePreview[];
}

export interface RecordFilter {
  column_id: string;
  op: FilterOp;
  value?: FilterValue;
}

export interface RecordSort {
  by: string;
  direction: SortDirection;
}

export interface RecordQuery {
  /** Return only these live columns; null returns all, [] returns metadata only. */
  columns?: string[] | null;
  filters?: RecordFilter[];
  /** Text to find in any live text column or select option label, ignoring case. */
  search?: string | null;
  sort?: RecordSort;
  skip?: number;
  limit?: number;
}

/** What a count narrows by: a query's filters and search, without its order or page. */
export type RecordCountQuery = Pick<RecordQuery, "filters" | "search">;

export interface RecordCount {
  /** How many records match, up to the cap. */
  count: number;
  /** Whether more match than the cap, so `count` is a floor. */
  capped: boolean;
}

export interface RecordBatchFailure {
  /** The record's position in the batch, from 0. */
  index: number;
  code: string;
  message: string;
  details: Record<string, unknown> | null;
}

export interface RecordBatchResult {
  created: number;
  /** How many existing records an `update_existing` batch changed. */
  updated?: number;
  failed: RecordBatchFailure[];
  /** When the import began, by the server's clock: sent back with its later batches. */
  as_of: string;
}

export interface RecordExportQuery extends RecordCountQuery {
  include_metadata?: boolean;
  sort?: RecordSort;
  /** The live columns to write, in order; `null` writes every live one. */
  columns?: string[] | null;
}

export interface RecordSource {
  kind: "user" | "agent" | "api" | "workflow" | "system";
  id: string | null;
  name: string;
  slug?: string | null;
  has_avatar?: boolean;
  avatar_color?: number | null;
  /** The agent whose suggestion the person accepted in this write, which is still theirs. */
  drafted_by_id?: string | null;
  drafted_by_name?: string | null;
}

export interface RecordRead {
  id: string;
  table_id: string;
  external_id: string | null;
  schema_version: number;
  values: Record<string, CellValue>;
  revision: number;
  created_by?: string | null;
  updated_by?: string | null;
  created_source?: RecordSource | null;
  updated_source?: RecordSource | null;
  created_at: string;
  updated_at?: string | null;
  /**
   * Each link column's records, by column id, named for showing. A linked table
   * the reader may not see is left out.
   */
  links?: Record<string, LinkedRecord[]>;
  /** Each agent-filled cell's origin, by column id; a cell a person wrote has none. */
  cell_meta?: Record<string, CellMeta>;
}

export interface CellSource {
  title: string;
  url: string;
}

/** Where an agent-filled cell came from. */
export interface CellMeta {
  state: "filled" | "needs_review" | "failed";
  agent_id: string | null;
  run_id: string | null;
  fill_id: string | null;
  sources: CellSource[];
  /** Why the agent was unsure, or why the cell could not be filled. */
  note: string | null;
  filled_at: string;
  /** Whether the agent wrote the cell's value; false when a person's value stands. */
  authored?: boolean;
}

/** Which cells a fill takes: empty ones, or with `refill` every one again. */
export interface FillMode {
  /** Fill every cell again, a person's edits included. */
  refill: boolean;
  /** With `refill`, only the cells the column's last refill did not reach. */
  rest: boolean;
}

export interface FillStart extends Partial<FillMode> {
  dry_run?: boolean;
}

export interface FillEstimate {
  cells: number;
  /** Cells past the per-run cap, left for a later fill. */
  more: number;
  per_cell_usd: string | null;
  total_usd: string | null;
  basis: "column" | "agent" | "none";
}

export type FillStopReason = "asked" | "budget" | "limit" | "access" | "changed" | "failed";

export interface FillRead {
  id: string;
  column_id: string;
  agent_id: string;
  runs_as_user_id: string | null;
  started_by: string | null;
  trigger: "manual" | "added" | "changed";
  refill: boolean;
  state: "running" | "done" | "stopped";
  stop_reason: FillStopReason | null;
  total: number;
  filled: number;
  review: number;
  failed: number;
  skipped: number;
  queued: number;
  /** The record whose cell the agent is filling right now, if any. */
  asking_record_id?: string | null;
  cost_usd: string;
  created_at: string;
  finished_at: string | null;
}

export interface FillOutcome {
  estimate: FillEstimate;
  fill: FillRead | null;
}

export interface FillStatus {
  fill: FillRead | null;
}

/** One record a link names: `LinkedRecord` in the service. */
export interface LinkedRecord {
  id: string;
  label: string;
}

export interface RecordList {
  items: RecordRead[];
  skip: number;
  limit: number;
  has_more: boolean;
}

export interface RecordCreate {
  external_id?: string | null;
  values: Record<string, CellValue>;
}

export interface RecordUpdate {
  expected_revision: number;
  values: Record<string, CellValue>;
  /** The caller's own agent run whose suggestion these values accept. */
  drafted_by_run_id?: string;
}

/** Ask an agent to write into a record's document. Mirrors `RecordDraftRequest`. */
export interface RecordDraftRequest {
  agent_id: string;
  instruction: string;
}

/** An asynchronous agent run, as `GET /run-requests/{id}` answers it. Mirrors `RunRequestRead`. */
export interface RunRequestRead {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | "steered";
  conversation_id: string;
  created_at: string;
  finished_at?: string | null;
  error?: string | null;
  result?: { run_id: string; output: string; status: string } | null;
}

export type ViewKind = "table" | "kanban" | "list" | "calendar" | "timeline";
export type ViewVisibility = "private" | "shared";

export interface TableDisplay {
  /** Custom column UUIDs and system field names, in presentation order. */
  column_order: string[];
  hidden_system_columns: SystemColumnKey[];
  wrap_text: boolean;
  date_format: "locale" | "iso" | "day_first" | "month_first" | "long";
  time_format: "locale" | "24h" | "12h" | "hidden";
}

export interface TableViewConfig {
  /** Absent in older saved views. */
  display?: TableDisplay;
  filters: RecordFilter[];
  search: string | null;
  sort: RecordSort;
  /** `null` means every live column. */
  visible_columns: string[] | null;
  /** A live `single_select` column - required for a kanban view. */
  group_by: string | null;
  /** Where a calendar view places its records; absent on every other kind. */
  calendar?: CalendarConfig | null;
  /** What a timeline view draws its bars by; absent on every other kind. */
  timeline?: TimelineConfig | null;
  /** A kanban view's rows, lane limits and sums; absent or null shows lanes only. */
  kanban?: KanbanConfig | null;
}

/** The highest lane limit a board keeps; `MAX_COLUMN_LIMIT` in the service. */
export const MAX_COLUMN_LIMIT = 999;

export interface KanbanConfig {
  /** A live `single_select`, `user` or `agent` column: one row of lanes per value. */
  swimlane_by?: string | null;
  /** How many records a lane holds before it is marked, by its option id. */
  column_limits?: Record<string, number>;
  /** A live `number`, `integer` or `rating` column summed per lane and row. */
  card_sum_field?: string | null;
  /** Run the board in sprints. Mirrors `SprintConfig`. */
  sprint?: SprintConfig | null;
}

export interface SprintConfig {
  /** This table's link column to the table of sprints. */
  link_field: string;
  /** The sprints table's date columns they start and end on. */
  start_field: string;
  end_field: string;
  /** The lanes whose records count as done. */
  done_lanes: string[];
  /** A person column the summary totals each person's work by. */
  assignee_field?: string | null;
}

export interface SprintRef {
  record_id: string;
  name: string;
  start: string;
  end: string;
}

/** Where a board's running sprint stands. Mirrors `SprintRead`. */
export interface SprintRead {
  view_id: string;
  sprint: SprintRef | null;
  next_sprint: SprintRef | null;
  day: number | null;
  days: number | null;
  unit: "points" | "records";
  total: number;
  done: number;
  records: number;
  /** Every unfinished record, past the summary's first ones too; completed 500 a call. */
  open_records: { record_id: string; revision: number }[];
  /** More unfinished records than one read lists: complete, then read again. */
  open_capped?: boolean;
  burndown: { day: string; remaining: number; ideal: number }[];
  assignees: { user_id: string | null; total: number; done: number }[];
  capped: boolean;
}

export interface SprintComplete {
  sprint_id: string;
  move_to: string | null;
  records: { record_id: string; expected_revision: number }[];
}

export interface SprintCompleteResult {
  moved: string[];
  failed: {
    record_id: string;
    code: "revision_conflict" | "not_found" | "not_in_sprint" | "refused";
    message: string;
  }[];
}

export type TimelineScale = "week" | "month" | "quarter";

export interface TimelineConfig {
  /** A live `date` or `datetime` column: where a bar starts. */
  start_field: string;
  /** A live column of the start's type: where a bar ends. Only an end makes a marker. */
  end_field: string;
  title_field: string | null;
  /** A live `single_select` or `link` column the rows group by. */
  group_by: string | null;
  /** A live `single_select` column; an option coloured yellow marks its records at risk. */
  status_field: string | null;
  /** A live person or agent column shown beside each row. */
  owner_field: string | null;
  /** A live number, integer or rollup column holding 0 to 100. */
  progress_field: string | null;
  /** A live `link` column to this same table naming what blocks a record. */
  dependency_field: string | null;
  /** A live `boolean` column: a marker with it set draws a line across the view. */
  line_field: string | null;
  scale: TimelineScale;
}

export interface TimelineItem {
  record: RecordRead;
  title: string;
  shape: "bar" | "marker" | "unscheduled";
}

export interface TimelineRead {
  view_id: string;
  items: TimelineItem[];
  capped: boolean;
  unscheduled: TimelineItem[];
  unscheduled_total: number;
}

export type CalendarMode = "month" | "week" | "day";

/** Something drawn under a calendar, read-only: another table's calendar, my tasks, agent runs. */
export type CalendarLayer =
  { kind: "view"; view_id: string } | { kind: "my_tasks" } | { kind: "agent_runs" };

export interface CalendarConfig {
  /** A live `date` or `datetime` column: where a record starts. */
  date_field: string;
  /** A live column of the start's type: where a multi-day record ends. */
  end_field: string | null;
  /** The column a record is titled by; `null` uses its first text. */
  title_field: string | null;
  /** A live `single_select` column whose option colours the record. */
  color_by: string | null;
  mode: CalendarMode;
  layers: CalendarLayer[];
}

export interface CalendarRecord {
  id: string;
  revision: number;
  title: string;
  /** As stored: `YYYY-MM-DD` for a date column, an ISO instant for a datetime one. */
  start: string;
  end: string | null;
  color: OptionColor | null;
}

export interface CalendarAgentRun {
  trigger_id: string;
  agent_id: string;
  agent_name: string;
  agent_slug: string | null;
  agent_has_avatar: boolean;
  agent_avatar_color: number | null;
  one_shot: boolean;
  expected_seconds: number | null;
  task_id: string | null;
  task_table_id: string | null;
  can_run: boolean;
  /** A task's scheduled work, moved by changing the task's start. */
  can_move: boolean;
}

export interface CalendarLayerItem {
  id: string;
  title: string;
  start: string;
  end: string | null;
  color: OptionColor | null;
  table_id: string | null;
  record_id: string | null;
  run: CalendarAgentRun | null;
}

export interface CalendarLayerRead {
  key: string;
  kind: CalendarLayer["kind"];
  /** The other table's name for a view layer; empty for the built-in ones and hidden ones. */
  label: string;
  /** False when the viewer may not read what it shows: it is left out. */
  available: boolean;
  capped: boolean;
  items: CalendarLayerItem[];
}

/** A CSV file imported in the background, and how far it got. */
export interface TableImport {
  id: string;
  table_id: string;
  created_by: string | null;
  file_name: string;
  size_bytes: number;
  /** How much of the file has been uploaded. */
  received_bytes: number;
  /** How long every part but the last is. */
  part_bytes: number;
  state: "uploading" | "running" | "done" | "stopped";
  stop_reason:
    "asked" | "limit" | "access" | "unreadable" | "expired" | "failed" | "changed" | null;
  /** How many of the file's bytes have been imported. */
  offset: number;
  /** Rows read so far, the header not counted. */
  rows: number;
  created: number;
  updated: number;
  refused: number;
  /** The first rows refused, with their line in the file. */
  failures: { line: number; message: string }[];
  created_at: string;
  finished_at: string | null;
}

export interface TableImports {
  /** Newest first. */
  imports: TableImport[];
  records: number;
  record_limit: number;
  max_bytes: number;
  part_bytes: number;
}

export interface ImportCreate {
  file_name: string;
  size_bytes: number;
  delimiter: "," | ";";
  /** Per file column: a column id, `external_id`, or null for one not imported. */
  mapping: (string | null)[];
  update_existing: boolean;
  /** The IANA zone a timestamp without an offset is read in, as `Date.parse` reads it here. */
  time_zone: string;
}

export interface CalendarRead {
  view_id: string;
  /** The column each record's `start` was read from: what a drag writes, whatever is chosen since. */
  date_field: string;
  /** The column each record's `end` was read from, if any. */
  end_field: string | null;
  records: CalendarRecord[];
  capped: boolean;
  /** Records the view matches that have no start date. */
  undated: number;
  layers: CalendarLayerRead[];
}

export interface TableViewRead {
  id: string;
  table_id: string;
  owner_user_id: string;
  name: string;
  kind: ViewKind;
  visibility: ViewVisibility;
  config: TableViewConfig;
  /** Whether this caller may rename or reconfigure this view - needs `tables:edit` on the table. Only its owner reshares it. */
  can_manage: boolean;
  /** Whether this caller may delete this view - its owner, even without edit access to the table. */
  can_delete: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface TableViewList {
  items: TableViewRead[];
  total: number;
}

export interface TableViewCreate {
  name: string;
  kind: ViewKind;
  visibility?: ViewVisibility;
  config?: Partial<TableViewConfig>;
}

export interface TableViewUpdate {
  name?: string;
  visibility?: ViewVisibility;
  /**
   * A complete config, never a patch: the backend replaces the whole stored blob
   * when this is sent, filling any field the caller left out with its own default
   * rather than keeping the view's current value - so `{ sort }` alone would
   * silently reset the view's filters, visible columns and grouping. A caller that
   * wants to change one part of a view's config must merge it with the view's
   * current `config` first.
   */
  config?: TableViewConfig;
}

/** An empty, unfiltered config - the default a new view starts from. */
export function emptyViewConfig(): TableViewConfig {
  return {
    filters: [],
    search: null,
    sort: { by: "created_at", direction: "asc" },
    visible_columns: null,
    group_by: null,
  };
}

/**
 * A workflow a table runs when a record is added, changed or deleted - its "Table record"
 * trigger node, switched on by publishing it. Mirrors `TableTriggerRead`. It runs
 * the version that switched it on, as the member who published that version.
 */
export interface TableTriggerRead {
  id: string;
  table_id: string;
  workflow_id: string;
  workflow_name: string;
  workflow_version_id: string;
  version_number: number;
  node_instance_id: string;
  revision: number;
  filters: RecordFilter[];
  /** Which of a record's events start it. */
  events: ("created" | "updated" | "deleted")[];
  /** A change starts it only when one of these columns changed; any change when empty. */
  watched_column_ids: string[];
  execution_principal_user_id: string | null;
  is_active: boolean;
  activated_at: string | null;
  created_at: string | null;
}

export interface TableTriggerList {
  items: TableTriggerRead[];
}

/** Pause or resume it. Mirrors `TableTriggerUpdate`. */
export interface TableTriggerUpdate {
  is_active: boolean;
}

export type AdmissionStatus = "queued" | "filtered" | "blocked" | "failed";

/** What one added record led to, for one trigger. Mirrors `TableTriggerAdmissionRead`. */
export interface TableTriggerAdmission {
  id: string;
  trigger_revision: number;
  status: AdmissionStatus;
  reason: string | null;
  workflow_run_id: string | null;
  created_at: string;
}

export interface TableTriggerAdmissionList {
  items: TableTriggerAdmission[];
  total: number;
}

/** One change to a record, newest first; an update names only the cells it changed. */
export interface RecordRevision {
  revision: number;
  /** `retype`: a change of its column's type rewrote or emptied the cell. */
  operation: "create" | "update" | "retype";
  at: string;
  actor: RecordSource | null;
  /** An update's changed cells as they were; a cell absent here was empty. */
  before: Record<string, CellValue>;
  after: Record<string, CellValue>;
  /** A `retype`'s old values as their old column read them, by column id. */
  before_text?: Record<string, string>;
}

export interface RecordRevisionList {
  items: RecordRevision[];
  has_more: boolean;
}

export interface CommentMention {
  id: string;
  name: string;
}

export interface RecordComment {
  id: string;
  record_id: string;
  /** The first comment of its thread; `null` on a thread's first comment. */
  parent_id: string | null;
  body: string;
  author: RecordSource;
  mentions: CommentMention[];
  created_at: string;
  edited_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
}

export interface RecordCommentList {
  items: RecordComment[];
  has_more: boolean;
}

export interface RecordCommentCreate {
  body: string;
  parent_id?: string | null;
  mentions?: string[];
  /** An agent the comment asks with `@`; its answer waits for the asker to post it. */
  ask_agent_id?: string;
}

export interface RecordCommentUpdate {
  body: string;
  mentions?: string[];
}

export interface RecordCommentWrite {
  comment: RecordComment;
  /** People the comment named who cannot open the table, so were not told. */
  unreached: string[];
  /** The run answering a comment that asked an agent. */
  asked?: RunRequestRead | null;
}

/** An agent the caller asked in a record's comments, its answer awaiting them. */
export interface RecordCommentAnswer {
  request: RunRequestRead;
  agent_id: string;
  /** Empty once the agent is deleted. */
  agent_name: string;
  thread_id: string;
  /** Exactly what posting writes in the thread, once there is an answer. */
  comment?: string | null;
  /** The answer is longer than a comment, so `comment` is cut. */
  shortened?: boolean;
}

export interface RecordCommentAnswerList {
  items: RecordCommentAnswer[];
}

/** A record that reads as a page, found by its title. Mirrors `PageHit`. */
export interface PageHit {
  table_id: string;
  table_name: string;
  record_id: string;
  title: string;
}

export interface PageSearch {
  items: PageHit[];
  has_more: boolean;
}

export interface LinkedFromRecord {
  table_id: string;
  table_name: string;
  column_id: string;
  column_label: string;
  record_id: string;
  title: string;
}

export interface RecordLinkedFrom {
  records: LinkedFromRecord[];
  projects: { id: string; name: string }[];
  has_more: boolean;
}
