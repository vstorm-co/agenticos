"use client";

import type { HTMLAttributes } from "react";
import { motion } from "motion/react";
import { useLocale, useTranslations } from "next-intl";
import { AlertTriangle, CalendarDays, Check, GripVertical, MoreHorizontal } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PresenceBadge } from "@/components/agents/presence-badge";
import { presenceLine } from "@/components/chat/agent-presence-section";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useAgentPresence } from "@/hooks/use-agent-presence";
import type { AgentPresence } from "@/lib/agent-presence-api";
import { formatNumber } from "@/lib/format";
import { recordCellText } from "@/lib/format-cell-value";
import { cn } from "@/lib/utils";
import type { ColumnDef, RecordRead } from "@/types/tables";
import { selectChips } from "./option-chip";
import { useTableDisplay } from "./table-display-context";

/** The most fields a card shows under its title: enough to tell cards apart. */
const CARD_FIELDS = 4;

export const KANBAN_CARD =
  "group border-border/60 bg-card hover:border-foreground/20 has-[[data-kanban-actions][data-state=open]]:border-foreground/20 relative isolate cursor-pointer space-y-3 rounded-xl border p-3.5 text-sm shadow-sm transition-[border-color,box-shadow] hover:shadow-md";

/** Where a card can be moved to from its menu: a lane, and on a board with rows, a row too. */
export interface MoveTarget {
  key: string;
  label: string;
}

const NUMBER_TYPES = new Set(["number", "integer", "rating", "autonumber"]);
const DATE_TYPES = new Set(["date", "datetime"]);
const PROSE_TYPES = new Set(["text", "long_text", "rich_text"]);

function filled(value: unknown): boolean {
  return (
    value !== null &&
    value !== undefined &&
    value !== "" &&
    !(Array.isArray(value) && !value.length)
  );
}

/**
 * What a card leads with. A board keyed by a generated number (TASK-5) reads
 * by its first filled text column instead, with the key as a small label
 * above it, the way a tracker shows an issue.
 */
export function cardHeading(
  record: RecordRead,
  titleColumn: ColumnDef,
  properties: ColumnDef[],
): { keyColumn: ColumnDef | null; headline: ColumnDef; rest: ColumnDef[] } {
  if (titleColumn.type === "autonumber") {
    const text = properties.find(
      (column) => column.type === "text" && filled(record.values[column.id]),
    );
    if (text) {
      return {
        keyColumn: titleColumn,
        headline: text,
        rest: properties.filter((column) => column.id !== text.id),
      };
    }
  }
  return { keyColumn: null, headline: titleColumn, rest: properties };
}

/**
 * A card's fields without a column of labels: options as their coloured
 * chips, people and agents as themselves, a number beside its column's name
 * ("5 Points"), a date behind a calendar, a ticked box by its name, and text
 * as a muted line. Each value keeps its column's name for a screen reader
 * and on hover.
 */
export function KanbanFields({
  record,
  properties,
  boolLabel,
}: {
  record: RecordRead;
  properties: ColumnDef[];
  boolLabel: (value: boolean) => string;
}) {
  const locale = useLocale();
  const display = useTableDisplay();
  const shown = properties
    .map((column) => ({ column, value: record.values[column.id] ?? null }))
    .filter(({ column, value }) => filled(value) && !(column.type === "boolean" && value !== true))
    .slice(0, CARD_FIELDS);
  if (shown.length === 0) return null;
  const prose = shown.filter(({ column }) => PROSE_TYPES.has(column.type));
  const chips = shown.filter(({ column }) => !PROSE_TYPES.has(column.type));
  const text = (column: ColumnDef) => recordCellText(column, record, boolLabel, locale, display);
  return (
    <div className="space-y-2 text-xs" data-kanban-fields>
      {prose.map(({ column }) => (
        <p
          key={column.id}
          title={column.label}
          className={cn(
            "text-muted-foreground",
            display.wrap_text ? "break-words whitespace-pre-wrap" : "line-clamp-2",
          )}
        >
          <span className="sr-only">{column.label}: </span>
          {text(column)}
        </p>
      ))}
      {chips.length > 0 && (
        <ul className="flex flex-wrap items-center gap-1.5">
          {chips.map(({ column, value }) => {
            const chip = selectChips(column, value);
            return (
              <li key={column.id} title={column.label} className="flex max-w-full min-w-0">
                <span className="sr-only">{column.label}: </span>
                {chip ??
                  (NUMBER_TYPES.has(column.type) ? (
                    <span className="bg-muted inline-flex items-baseline gap-1 rounded-md px-1.5 py-0.5 leading-4">
                      <span className="font-medium tabular-nums">{text(column)}</span>
                      <span aria-hidden className="text-muted-foreground">
                        {column.label}
                      </span>
                    </span>
                  ) : DATE_TYPES.has(column.type) ? (
                    <span className="text-muted-foreground inline-flex items-center gap-1 leading-4">
                      <CalendarDays aria-hidden className="size-3.5" />
                      {text(column)}
                    </span>
                  ) : column.type === "boolean" ? (
                    <span className="text-muted-foreground inline-flex items-center gap-1 leading-4">
                      <Check aria-hidden className="size-3.5" />
                      <span aria-hidden>{column.label}</span>
                    </span>
                  ) : (
                    <span className="text-muted-foreground truncate leading-4">{text(column)}</span>
                  ))}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** The ids of the agents a record names in its agent columns, each once. */
function agentsOf(record: RecordRead, agentColumns: ColumnDef[]): string[] {
  const ids = agentColumns.flatMap((column) => {
    const value = record.values[column.id];
    return typeof value === "string" ? [value] : Array.isArray(value) ? value : [];
  });
  return [...new Set(ids.filter((id): id is string => typeof id === "string"))];
}

/**
 * The reader's agents by id, with what each is doing for them now - polled only
 * while the board has a column an agent can be assigned through.
 */
export function useAgentsAtWork(enabled: boolean): ReadonlyMap<string, AgentPresence> {
  const { data } = useAgentPresence(enabled);
  return new Map((data?.items ?? []).map((agent) => [agent.agent_id, agent]));
}

/** One line per agent assigned to the record that is busy or waits on the reader. */
function AgentsAtWork({
  record,
  agentColumns,
  presence,
}: {
  record: RecordRead;
  agentColumns: ColumnDef[];
  presence: ReadonlyMap<string, AgentPresence>;
}) {
  const t = useTranslations("chat.presence");
  const tTools = useTranslations("chat.tools");
  const busy = agentsOf(record, agentColumns)
    .map((id) => presence.get(id))
    .filter((agent): agent is AgentPresence => agent !== undefined && agent.state !== "idle");
  if (busy.length === 0) return null;
  return (
    <ul className="space-y-1 text-xs" data-kanban-agents>
      {busy.map((agent) => {
        const run = agent.runs[0];
        const line = run ? presenceLine(run, t, tTools) : "";
        return (
          <li key={agent.agent_id} className="flex min-w-0 items-center gap-2">
            <PresenceBadge state={agent.state} label={line || agent.name}>
              <AgentAvatar
                agentId={agent.agent_id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="sm"
                className="size-5"
              />
            </PresenceBadge>
            <span className="min-w-0 truncate">
              <span className="font-medium">{agent.name}</span>
              {line && <span className="text-muted-foreground"> · {line}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** How many records a lane or row holds, against its limit when it has one. */
export function LaneCount({
  count,
  limit,
  more = false,
  partial = false,
}: {
  count: number;
  limit?: number;
  /** The lane holds more cards than are loaded, so `count` is only how many at least. */
  more?: boolean;
  /**
   * The board is not all loaded, but nothing says the rest is in this lane: `count`
   * is a lower bound, and reaching the limit is not evidence of passing it.
   */
  partial?: boolean;
}) {
  const t = useTranslations("tables.kanban");
  const orMore = more || partial;
  const shown = orMore ? `${count}+` : count;
  if (limit === undefined) return <Badge variant="secondary">{shown}</Badge>;
  // More than the loaded cards and already at the limit is over it; under the
  // limit with more to come is not known to be within it. A board's unloaded
  // cards may all sit in other lanes, so they prove nothing here (#3959 review).
  const over = count > limit || (more && count >= limit);
  return (
    <Badge
      variant={over ? "destructive" : "secondary"}
      data-over-limit={over || undefined}
      title={
        over
          ? t("overLimit", { count: shown, limit })
          : t(orMore ? "lowerBound" : "withinLimit", { count, limit })
      }
    >
      {t("countOfLimit", { count: shown, limit })}
    </Badge>
  );
}

/** The total of a number column over some records; empty cells count as nothing. */
export function sumOf(records: RecordRead[], column: ColumnDef): number {
  return records.reduce((total, record) => {
    const value = record.values[column.id];
    return typeof value === "number" ? total + value : total;
  }, 0);
}

/**
 * A lane's or a row's total of the board's sum column, named by the column. With
 * cards still unloaded it says it totals the loaded ones: a "+" would not do, as
 * the rest may be negative (#3959 review).
 */
export function LaneSum({
  records,
  column,
  partial = false,
}: {
  records: RecordRead[];
  column: ColumnDef;
  partial?: boolean;
}) {
  const t = useTranslations("tables.kanban");
  const locale = useLocale();
  const values = {
    sum: formatNumber(sumOf(records, column), locale),
    column: column.label,
    count: records.length,
  };
  return (
    <span className="text-muted-foreground text-xs tabular-nums" data-kanban-sum>
      {partial ? t("sumLoaded", values) : t("sum", values)}
    </span>
  );
}

export function KanbanCard({
  record,
  titleColumn,
  properties,
  boolLabel,
  dragProps,
  onOpen,
  conflict,
  onReload,
  onDiscard,
  moveTargets,
  onMoveTo,
  canEdit,
  agentColumns,
  presence,
}: {
  record: RecordRead;
  titleColumn: ColumnDef;
  /** The columns a card shows under its title, each with its value - empty ones left out. */
  properties: ColumnDef[];
  boolLabel: (value: boolean) => string;
  dragProps: HTMLAttributes<HTMLDivElement>;
  onOpen: () => void;
  conflict: boolean;
  onReload: () => void;
  onDiscard: () => void;
  moveTargets: MoveTarget[];
  onMoveTo: (key: string) => void;
  /** No "Move to" menu for a caller who cannot write - absent, not disabled. */
  canEdit: boolean;
  /** The live agent columns, whose agents' work the card shows. */
  agentColumns: ColumnDef[];
  presence: ReadonlyMap<string, AgentPresence>;
}) {
  const t = useTranslations("tables.kanban");
  const locale = useLocale();
  const display = useTableDisplay();
  const heading = cardHeading(record, titleColumn, properties);
  const title = recordCellText(heading.headline, record, boolLabel, locale, display);
  const key = heading.keyColumn
    ? recordCellText(heading.keyColumn, record, boolLabel, locale, display)
    : null;

  return (
    <motion.div
      layout="position"
      layoutId={record.id}
      transition={{ duration: 0.18 }}
      className="min-w-0"
    >
      <div
        {...dragProps}
        className={KANBAN_CARD}
        data-touch-drag-handle={dragProps.onPointerDown ? true : undefined}
      >
        <div className="flex items-start justify-between gap-2">
          {dragProps.onPointerDown && (
            <span
              aria-hidden
              data-kanban-handle
              className="text-muted-foreground touch:flex relative z-10 -my-2 -ms-3 -me-1 hidden h-11 w-9 shrink-0 touch-none items-center justify-center select-none max-sm:flex"
            >
              <GripVertical className="size-4" />
            </span>
          )}
          <div className="min-w-0 flex-1">
            {key && (
              <p className="text-muted-foreground mb-1 font-mono text-[11px] leading-4 tracking-wide">
                {key}
              </p>
            )}
            <button
              type="button"
              onClick={onOpen}
              className="focus-visible:after:outline-ring block w-full min-w-0 text-left leading-5 font-medium break-words outline-none after:absolute after:inset-0 after:rounded-xl focus-visible:after:outline-2 focus-visible:after:-outline-offset-2"
            >
              {title || record.id}
            </button>
          </div>
          {canEdit && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  data-kanban-actions
                  variant="ghost"
                  size="icon"
                  className="touch:opacity-100 relative z-10 size-7 shrink-0 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
                  aria-label={t("moveTo")}
                >
                  <MoreHorizontal className="size-4" aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 min-w-48 overflow-y-auto">
                {moveTargets.map((target) => (
                  <DropdownMenuItem key={target.key} onSelect={() => onMoveTo(target.key)}>
                    {target.label}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
        <KanbanFields record={record} properties={heading.rest} boolLabel={boolLabel} />
        <AgentsAtWork record={record} agentColumns={agentColumns} presence={presence} />
        {conflict && (
          <div className="bg-destructive/10 text-destructive relative z-10 space-y-1.5 rounded-md p-2 text-xs">
            <div className="flex items-center gap-1.5">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span>{t("conflict")}</span>
            </div>
            <div className="flex gap-2">
              <button type="button" className="underline" onClick={onReload}>
                {t("reloadAndReapply")}
              </button>
              <button type="button" className="underline" onClick={onDiscard}>
                {t("discard")}
              </button>
            </div>
          </div>
        )}
      </div>
    </motion.div>
  );
}
