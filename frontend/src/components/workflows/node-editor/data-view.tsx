"use client";

import { type DragEvent, useDeferredValue, useMemo, useState } from "react";
import {
  Asterisk,
  Braces,
  Calendar,
  Circle,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Fingerprint,
  Hash,
  List,
  type LucideIcon,
  ToggleLeft,
  Type,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { toast } from "sonner";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { placeholderText } from "@/lib/workflows/template-text";
import { Input, Button } from "@/components/ui";
import { JsonView } from "@/components/ui/json-view";
import { outputFieldPaths } from "@/components/workflows/property-panel/bindings";
import { resolveFieldType, schemaTypeToken } from "@/components/workflows/validation/schema";
import { startFieldDrag } from "@/lib/workflows/field-drag";
import { type PlainType, plainType } from "@/lib/workflows/plain-types";
import { SHOWN_ROWS, cellText, schemaOf, tableOf, typeOf } from "@/lib/workflows/step-data";
import type { NodeDefinition, Uuid } from "@/lib/workflows/types";
import { cn } from "@/lib/utils";

type Names = ReadonlyMap<Uuid, string>;
const EMPTY_NAMES: Names = new Map();

/** Headings carry the whole port via an empty path. */
export function fieldDrag(source: Uuid, path: string[], type: string, reference: string) {
  return {
    draggable: true,
    onDragStart(event: DragEvent) {
      event.stopPropagation();
      startFieldDrag(event, { nodeId: source, path, type }, reference);
    },
  };
}

/** Share one clipboard timer across the entire table or tree. */
function useFieldActions(source: Uuid | undefined, names: Names = EMPTY_NAMES) {
  const t = useTranslations("workflows");
  const common = useTranslations("common");
  const feedback = useTranslations("chat.copy");
  const { copy, copied } = useCopyToClipboard();
  const [last, setLast] = useState<string>();
  return (path: string[] | undefined, type: string) => {
    if (source === undefined || path === undefined)
      return { drag: { draggable: false }, button: null };
    const text = placeholderText(source, path, names);
    const done = copied && last === text;
    const label = done
      ? feedback("copiedToClipboard")
      : t("copyFieldReference", { reference: text });
    const drag = fieldDrag(source, path, type, text);
    return {
      drag,
      button: (
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground hover:bg-accent focus-visible:ring-ring inline-flex size-5 shrink-0 cursor-grab items-center justify-center rounded align-middle focus-visible:ring-2 active:cursor-grabbing"
          aria-label={label}
          title={label}
          {...drag}
          onClick={async () => {
            if (await copy(text)) setLast(text);
            else toast.error(common("copyFailed"));
          }}
        >
          {done ? (
            <Check aria-hidden className="text-success size-3.5" />
          ) : (
            <Copy aria-hidden className="size-3" />
          )}
        </button>
      ),
    };
  };
}

type FieldActions = ReturnType<typeof useFieldActions>;

type View = "table" | "record" | "json" | "schema";
const VIEWS: View[] = ["table", "record", "json", "schema"];

/**
 * One step's data, as rows (a list of records as a table, anything
 * else as one row), one record at a time, as JSON, and as its fields with their types - the
 * paths a later step reads.
 *
 * Given the step it came from (`source`), a column or a field can be dragged
 * onto a setting, which then reads it from that step. `order` names the fields
 * in the order the table view shows them - a table's columns, for a step that
 * reads one.
 */
export function DataView({
  value,
  source,
  names,
  order,
}: {
  value: Record<string, unknown>;
  source?: Uuid;
  names?: Names;
  order?: readonly string[];
}) {
  const t = useTranslations("workflows");
  const actions = useFieldActions(source, names);
  const [view, setView] = useState<View>("table");
  const [query, setQuery] = useState("");
  const filter = useDeferredValue(query.trim().toLowerCase());

  return (
    <div className="space-y-2">
      <div
        role="group"
        aria-label={t("dataViews")}
        className="bg-muted inline-flex flex-wrap rounded-md p-0.5"
      >
        {VIEWS.map((option) => (
          <button
            key={option}
            type="button"
            aria-pressed={view === option}
            onClick={() => {
              setView(option);
              setQuery("");
            }}
            className={cn(
              "rounded px-2 py-0.5 text-xs",
              view === option
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {t(`dataView.${option}`)}
          </button>
        ))}
      </div>
      <FieldSearch query={query} onChange={setQuery} />
      {filter ? (
        <MatchingFields value={value} filter={filter} actions={actions} />
      ) : (
        <>
          {view === "record" && <RecordView value={value} actions={actions} order={order} />}
          {view === "json" && (
            <JsonView
              value={value}
              fieldAction={
                source === undefined
                  ? undefined
                  : (path, child) => actions(path, typeOf(child)).button
              }
            />
          )}
          {view === "table" && <TableView value={value} actions={actions} order={order} />}
          {view === "schema" && <SchemaView value={value} actions={actions} />}
        </>
      )}
    </div>
  );
}

const DRAGGABLE = "cursor-grab active:cursor-grabbing hover:text-foreground";

function FieldSearch({ query, onChange }: { query: string; onChange: (query: string) => void }) {
  const t = useTranslations("workflows");
  return (
    <Input
      type="search"
      aria-label={t("dataFind")}
      placeholder={t("dataFind")}
      value={query}
      onChange={(event) => onChange(event.target.value)}
      className="h-8"
    />
  );
}

const MAX_MATCHES = 100;

function MatchingFields({
  value,
  filter,
  actions,
}: {
  value: Record<string, unknown>;
  filter: string;
  actions: FieldActions;
}) {
  const t = useTranslations("workflows");
  // Unlike the schema preview, search every record, retaining its concrete index.
  const matches = useMemo(() => {
    const fields: { path: string[]; type: string }[] = [];
    function visit(object: object, prefix: string[]) {
      for (const [key, child] of Object.entries(object)) {
        if (fields.length > MAX_MATCHES) return;
        const path = [...prefix, key];
        if (path.join(".").toLowerCase().includes(filter))
          fields.push({ path, type: typeOf(child) });
        if (child !== null && typeof child === "object" && path.length < 64) visit(child, path);
      }
    }
    visit(value, []);
    return fields;
  }, [value, filter]);
  if (!matches.length) return <p className="text-muted-foreground text-xs">{t("dataNoMatch")}</p>;
  return (
    <ul>
      {matches.slice(0, MAX_MATCHES).map(({ path, type }) => (
        <FieldRow
          key={JSON.stringify(path)}
          name={path.join(".")}
          token={type}
          action={actions(path, type)}
        />
      ))}
      {matches.length > MAX_MATCHES && (
        <li className="text-muted-foreground text-xs">{t("dataRefine", { count: MAX_MATCHES })}</li>
      )}
    </ul>
  );
}

function RecordView({
  value,
  actions,
  order,
}: {
  value: Record<string, unknown>;
  actions: FieldActions;
  order?: readonly string[];
}) {
  const t = useTranslations("workflows");
  const [selected, setSelected] = useState(0);
  const { rows, paths, listKey, columns } = useMemo(() => tableOf(value, order), [value, order]);
  const index = Math.min(selected, rows.length - 1);
  const row = rows[index];
  if (!row) return <p className="text-muted-foreground text-xs">{t("dataEmpty")}</p>;
  const keys = [...new Set([...columns, ...Object.keys(row)])].filter((key) =>
    Object.hasOwn(row, key),
  );
  return (
    <div className="space-y-2">
      {rows.length > 1 && (
        <div className="flex items-center justify-between gap-2 text-xs">
          <Button
            variant="outline"
            size="sm"
            aria-label={t("dataPreviousRecord")}
            disabled={index === 0}
            onClick={() => setSelected(index - 1)}
          >
            <ChevronLeft aria-hidden className="size-4" />
          </Button>
          <span aria-live="polite">
            {index + 1} / {rows.length}
          </span>
          <Button
            variant="outline"
            size="sm"
            aria-label={t("dataNextRecord")}
            disabled={index === rows.length - 1}
            onClick={() => setSelected(index + 1)}
          >
            <ChevronRight aria-hidden className="size-4" />
          </Button>
        </div>
      )}
      {!keys.length && <p className="text-muted-foreground text-xs">{t("dataEmpty")}</p>}
      <dl className="divide-border divide-y text-xs">
        {keys.map((key) => {
          const path = paths[key];
          if (!path) return null;
          const cell = row[key];
          const { drag, button } = actions(
            listKey === undefined ? path : [listKey, String(index), ...path],
            typeOf(cell),
          );
          return (
            <div
              key={key}
              {...drag}
              className={cn(
                "grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-start gap-2 py-2 [overflow-wrap:anywhere]",
                drag.draggable && DRAGGABLE,
              )}
            >
              <dt className="text-muted-foreground">{path.join(".")}</dt>
              <dd className="flex min-w-0 items-start gap-1">
                <span className="min-w-0 flex-1 whitespace-pre-wrap">
                  {typeof cell === "string" ? cell : JSON.stringify(cell, null, 2)}
                </span>
                {button}
              </dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}

function TableView({
  value,
  actions,
  order,
}: {
  value: Record<string, unknown>;
  actions: FieldActions;
  order?: readonly string[];
}) {
  const t = useTranslations("workflows");
  const [everyRow, setEveryRow] = useState(false);
  const { columns, rows, paths, listKey } = tableOf(value, order);
  const shown = everyRow ? rows : rows.slice(0, SHOWN_ROWS);
  if (columns.length === 0)
    return <p className="text-muted-foreground text-xs">{t("dataEmpty")}</p>;
  return (
    <div className="space-y-1">
      <div className="border-border overflow-x-auto rounded-md border">
        <table className="w-full text-xs">
          <thead className="bg-muted/50 text-muted-foreground">
            <tr>
              {columns.map((column) => {
                const label = paths[column]?.at(-1) ?? column;
                const prefix = paths[column]?.slice(0, -1).join(".");
                const { drag, button } = actions(
                  listKey === undefined ? paths[column] : undefined,
                  typeOf(rows[0]?.[column]),
                );
                return (
                  <th
                    key={column}
                    aria-label={prefix ? prefix + "." + label : label}
                    {...drag}
                    title={drag.draggable ? t("dataDragHint") : undefined}
                    className={cn(
                      "px-2 py-1 text-left font-medium whitespace-nowrap",
                      drag.draggable && DRAGGABLE,
                    )}
                  >
                    {/* The name reads first; where it sits stays visible, quieter. */}
                    <span className="opacity-60">{prefix && prefix + "."}</span>
                    <span className="text-foreground">{label}</span>
                    {button}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-border divide-y">
            {shown.map((row, index) => (
              <tr key={index}>
                {columns.map((column) => {
                  const value = row[column];
                  const path = paths[column];
                  const { drag, button } = actions(
                    value === undefined || path === undefined
                      ? undefined
                      : listKey === undefined
                        ? path
                        : [listKey, String(index), ...path],
                    typeOf(value),
                  );
                  const text = cellText(value);
                  return (
                    <td
                      key={column}
                      title={text}
                      aria-label={text}
                      {...drag}
                      className={cn("max-w-60 px-2 py-1 align-top", drag.draggable && DRAGGABLE)}
                    >
                      <div className="flex items-center gap-1">
                        <span className="min-w-0 truncate">{text}</span>
                        {listKey !== undefined && button}
                      </div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > SHOWN_ROWS && (
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground text-xs underline-offset-2 hover:underline"
          onClick={() => setEveryRow(!everyRow)}
        >
          {everyRow ? t("dataFewerRows") : t("dataMoreRows", { count: rows.length - SHOWN_ROWS })}
        </button>
      )}
    </div>
  );
}

function SchemaView({ value, actions }: { value: Record<string, unknown>; actions: FieldActions }) {
  const t = useTranslations("workflows");
  const fields = schemaOf(value);
  if (fields.length === 0) return <p className="text-muted-foreground text-xs">{t("dataEmpty")}</p>;
  return (
    <ul className="space-y-px">
      {fields.map((field) => (
        <FieldRow
          key={field.path}
          name={field.segments.join(".")}
          token={field.type}
          action={actions(field.segments, field.type)}
        />
      ))}
    </ul>
  );
}

const TYPE_ICON: Record<PlainType, LucideIcon> = {
  text: Type,
  number: Hash,
  yesNo: ToggleLeft,
  date: Calendar,
  id: Fingerprint,
  list: List,
  object: Braces,
  empty: Circle,
  any: Asterisk,
};

/**
 * One field a step hands on: an icon and a word for what it holds, and - where
 * it can be read from - a handle to drag it onto a parameter by.
 */
function FieldRow({
  name,
  token,
  action,
}: {
  name: string;
  /** The field's type token, or an observed value's type. */
  token: string;
  action: ReturnType<FieldActions>;
}) {
  const t = useTranslations("workflows");
  const kind = plainType(token);
  const Icon = TYPE_ICON[kind];
  return (
    <li
      {...action.drag}
      title={action.drag.draggable ? t("dataDragHint") : undefined}
      className={cn(
        "flex items-center gap-2 rounded-md px-1.5 py-1",
        action.drag.draggable && "hover:bg-accent cursor-grab active:cursor-grabbing",
      )}
    >
      <Icon aria-hidden="true" className="text-muted-foreground size-3.5 shrink-0" />
      <span className="min-w-0 font-mono text-[11.5px] [overflow-wrap:anywhere]">{name}</span>
      <span className="text-muted-foreground ml-auto shrink-0 text-xs">
        {t(`dataType.${kind}`)}
      </span>
      {action.button}
    </li>
  );
}

/**
 * The fields a step declares it hands on, from the catalog - what a later step
 * can bind to before any run has shown real data. A port is named only when the
 * step has more than one that carries fields. `fallback` when it declares none.
 */
export function DeclaredOutput({
  definition,
  source,
  names,
  intro,
  fallback,
}: {
  definition: NodeDefinition | null;
  source?: Uuid;
  names?: Names;
  /** What the list is, above it: a step not run yet, or one not tested yet. */
  intro: string;
  fallback: React.ReactNode;
}) {
  const actions = useFieldActions(source, names);
  const t = useTranslations("workflows");
  const [query, setQuery] = useState("");
  const filter = query.trim().toLowerCase();
  const ports = (definition?.ports ?? [])
    .filter((port) => port.kind === "output")
    .map((port) => ({
      port,
      paths: definition === null ? [] : outputFieldPaths(definition, port.id),
    }))
    .filter((entry) => entry.paths.length > 0);
  if (definition === null || ports.length === 0) return fallback;
  const filtered = ports.map(({ port, paths }) => ({
    port,
    paths: paths.filter((path) => path.join(".").toLowerCase().includes(filter)),
  }));
  return (
    <div className="space-y-1.5">
      <p className="text-muted-foreground text-xs">{intro}</p>
      <FieldSearch query={query} onChange={setQuery} />
      {filtered.every(({ paths }) => !paths.length) && (
        <p className="text-muted-foreground text-xs">{t("dataNoMatch")}</p>
      )}
      <ul className="space-y-px">
        {filtered.flatMap(({ port, paths }) =>
          paths.map((path) => {
            const type = schemaTypeToken(resolveFieldType(definition, port.id, path));
            const name = path.join(".");
            return (
              <FieldRow
                key={`${port.id}:${name}`}
                name={ports.length > 1 ? `${port.label} · ${name}` : name}
                token={type}
                action={actions(path, type)}
              />
            );
          }),
        )}
      </ul>
    </div>
  );
}
