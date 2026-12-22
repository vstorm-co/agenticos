"use client";

import { useState } from "react";
import { Command } from "cmdk";
import { Braces, Check, ChevronRight, SquareFunction } from "lucide-react";
import { useTranslations } from "next-intl";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { COMMAND_ITEM_FOCUS, MENU_ROW } from "@/components/ui/control-styles";
import { plainType } from "@/lib/workflows/plain-types";
import type { Uuid } from "@/lib/workflows/types";
import { cn } from "@/lib/utils";

import type { SourceCandidate } from "./bindings";
import { buildSourceTree, filterSourceTree, type SourceRow } from "./source-tree";

/**
 * A candidate as a builder reads it: the step's name, then the field - "Run an
 * agent › text". The port is named only when the step has more than one that
 * offers something, and the whole output reads as the step alone.
 */
export function sourceText(
  candidate: SourceCandidate,
  names: ReadonlyMap<Uuid, string>,
  candidates: readonly SourceCandidate[],
): string {
  const step = names.get(candidate.nodeId) ?? candidate.nodeLabel;
  const path = pathText(candidate, candidates);
  return path === null ? step : `${step} › ${path}`;
}

/** The part of `sourceText` after the step, or null for a step's whole output. */
function pathText(
  candidate: SourceCandidate,
  candidates: readonly SourceCandidate[],
): string | null {
  const ports = new Set(
    candidates.filter((other) => other.nodeId === candidate.nodeId).map((other) => other.port),
  );
  const path = [
    ...(ports.size > 1 ? [candidate.portLabel] : []),
    ...(candidate.fieldPath.length > 0 ? [candidate.fieldPath.join(".")] : []),
  ];
  return path.length === 0 ? null : path.join(" › ");
}

/** Where a field already reads from: its step is open when the picker is. */
type InUse = Pick<SourceCandidate, "nodeId" | "port" | "fieldPath">;

/** The folds that start open: the step and port a field reads from, and those a template names. */
function openFolds(
  current: InUse | undefined,
  referenced: readonly Pick<InUse, "nodeId" | "port">[],
): Set<string> {
  const open = new Set<string>();
  for (const { nodeId, port } of [...(current ? [current] : []), ...referenced]) {
    open.add(nodeId);
    open.add(`${nodeId}/${port}`);
  }
  // Each field the bound path runs through.
  if (current) {
    for (let depth = 1; depth < current.fieldPath.length; depth++) {
      open.add(`${current.nodeId}/${current.port}/${current.fieldPath.slice(0, depth).join("/")}`);
    }
  }
  return open;
}

/**
 * The "{ }" beside a parameter: every value an earlier step hands on that the
 * parameter can take, as a tree - a step, its ports when it has several, its
 * fields - each with the kind of value it is, and a filter above it. Steps start
 * folded, except the one the field reads from now and the ones a template names.
 * Picking one hands it to `onPick` - inserted into text, or read as the value.
 */
export function DataSourceMenu({
  candidates,
  names,
  label,
  disabled,
  pressed,
  current,
  referenced = [],
  expression = false,
  onPick,
}: {
  candidates: readonly SourceCandidate[];
  names: ReadonlyMap<Uuid, string>;
  /** What the button says it does, for its tooltip and a screen reader. */
  label: string;
  disabled?: boolean;
  /** Whether the parameter reads its value from a step now. */
  pressed?: boolean;
  /** What the parameter reads now, marked in the tree. */
  current?: InUse;
  /** Outputs a text parameter's template names, which start open. */
  expression?: boolean;
  referenced?: readonly Pick<InUse, "nodeId" | "port">[];
  onPick: (candidate: SourceCandidate) => void;
}) {
  const t = useTranslations("workflows");
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        aria-label={label}
        title={label}
        disabled={disabled}
        className={cn(
          "text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring flex h-6 items-center gap-1 rounded-md px-1.5 text-[11px] font-medium outline-none focus-visible:ring-2 disabled:opacity-50",
          pressed && "bg-accent text-foreground",
        )}
      >
        {expression ? (
          <SquareFunction aria-hidden="true" className="size-3.5" />
        ) : (
          <>
            <Braces aria-hidden="true" className="size-3.5" />
            {t("dataSourceButton")}
          </>
        )}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 overflow-hidden p-0">
        <SourcePicker
          candidates={candidates}
          names={names}
          current={current}
          referenced={referenced}
          onPick={(candidate) => {
            setOpen(false);
            onPick(candidate);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}

function SourcePicker({
  candidates,
  names,
  current,
  referenced,
  onPick,
}: {
  candidates: readonly SourceCandidate[];
  names: ReadonlyMap<Uuid, string>;
  current: InUse | undefined;
  referenced: readonly Pick<InUse, "nodeId" | "port">[];
  onPick: (candidate: SourceCandidate) => void;
}) {
  const t = useTranslations("workflows");
  const [query, setQuery] = useState("");
  const [folds, setFolds] = useState(() => openFolds(current, referenced));
  const tree = buildSourceTree(candidates, names);
  const filtered = filterSourceTree(tree, query);
  const filtering = query.trim() !== "";
  const isOpen = (row: SourceRow) => (filtering ? filtered.open : folds).has(row.id);
  const toggle = (row: SourceRow) =>
    setFolds((was) => {
      const next = new Set(was);
      if (!next.delete(row.id)) next.add(row.id);
      return next;
    });
  const isCurrent = (candidate: SourceCandidate) =>
    current !== undefined &&
    candidate.nodeId === current.nodeId &&
    candidate.port === current.port &&
    candidate.fieldPath.join("/") === current.fieldPath.join("/");

  const render = (row: SourceRow, depth: number): React.ReactNode => {
    const indent = { paddingLeft: `${0.5 + depth * 0.75}rem` };
    const itemClass = cn(COMMAND_ITEM_FOCUS, MENU_ROW, "cursor-pointer");
    if (row.kind === "group") {
      return (
        <div key={row.id}>
          <div className="text-muted-foreground py-1 pr-2 font-mono text-xs" style={indent}>
            {row.label}
          </div>
          {row.children.map((child) => render(child, depth + 1))}
        </div>
      );
    }
    if (row.kind === "step" || row.kind === "port") {
      const unfolded = isOpen(row);
      return (
        <div key={row.id}>
          <Command.Item
            value={`fold:${row.id}`}
            aria-expanded={unfolded}
            onSelect={() => toggle(row)}
            className={itemClass}
            style={indent}
          >
            <ChevronRight
              aria-hidden="true"
              className={cn("size-3.5 shrink-0 transition-transform", unfolded && "rotate-90")}
            />
            <span
              className={cn(
                "min-w-0 flex-1 truncate text-xs",
                row.kind === "step" && "font-medium",
              )}
            >
              {row.label}
            </span>
          </Command.Item>
          {unfolded && row.children.map((child) => render(child, depth + 1))}
        </div>
      );
    }
    const candidate = row.candidate as SourceCandidate;
    const chosen = isCurrent(candidate);
    const foldable = row.children.length > 0;
    const unfolded = foldable && isOpen(row);
    return (
      <div key={row.id}>
        <Command.Item
          value={candidate.key}
          data-current={chosen ? "true" : undefined}
          title={row.path === "" ? undefined : row.path}
          onSelect={() => onPick(candidate)}
          className={itemClass}
          style={indent}
        >
          {foldable && (
            <button
              type="button"
              tabIndex={-1}
              aria-label={t("dataSourceFieldFolds", { field: row.label })}
              aria-expanded={unfolded}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => {
                event.stopPropagation();
                toggle(row);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.stopPropagation();
                  event.preventDefault();
                  toggle(row);
                }
              }}
              className="hover:bg-accent -ml-1 flex size-4 shrink-0 items-center justify-center rounded"
            >
              <ChevronRight
                aria-hidden="true"
                className={cn("size-3.5 transition-transform", unfolded && "rotate-90")}
              />
            </button>
          )}
          <span className="truncate font-mono text-xs">
            {row.kind === "whole" ? t("dataSourceWhole") : row.label}
          </span>
          <span className="text-muted-foreground ml-auto shrink-0 text-xs">
            {t(`dataType.${plainType(candidate.typeToken)}`)}
          </span>
          {chosen && <Check aria-hidden="true" className="size-3.5 shrink-0" />}
        </Command.Item>
        {unfolded && row.children.map((child) => render(child, depth + 1))}
      </div>
    );
  };

  if (candidates.length === 0) {
    return <p className="text-muted-foreground px-2 py-3 text-xs">{t("bindingNoSources")}</p>;
  }
  return (
    <Command shouldFilter={false} loop>
      <Command.Input
        value={query}
        onValueChange={setQuery}
        aria-label={t("dataSourceSearch")}
        placeholder={t("dataSourceSearch")}
        className="placeholder:text-muted-foreground h-9 w-full border-b bg-transparent px-3 text-sm outline-none"
      />
      <Command.List className="max-h-72 scrollbar-thin overflow-y-auto overscroll-contain p-1">
        {filtered.rows.length === 0 ? (
          <p className="text-muted-foreground px-3 py-4 text-center text-xs">
            {t("dataSourceNoMatch")}
          </p>
        ) : (
          filtered.rows.map((row) => render(row, 0))
        )}
      </Command.List>
    </Command>
  );
}
