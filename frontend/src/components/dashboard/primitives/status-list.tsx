"use client";

import type { ReactNode } from "react";

import type { WidgetId } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { CardRows } from "./card-rows";

export type StatusTone = "ok" | "warn" | "err" | "neutral";

export interface StatusRow {
  /** Tells two rows of one name apart. Defaults to the label. */
  id?: string;
  label: string;
  sub?: string;
  /** The state in a word - colour never says it alone. */
  pill: string;
  tone: StatusTone;
  icon?: ReactNode;
  href?: string;
}

const DOT: Record<StatusTone, string> = {
  ok: "bg-success",
  warn: "bg-warning",
  err: "bg-destructive",
  neutral: "bg-muted-foreground",
};

/** A state: a dot and the word it stands for. */
export function StatusWord({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  return (
    <span className="text-muted-foreground inline-flex items-center gap-2 text-xs">
      <span className={cn("size-2 shrink-0 rounded-full", DOT[tone])} aria-hidden />
      <span className="max-w-40 truncate">{children}</span>
    </span>
  );
}

/** Things that each are in some state: a mark, a name, a quiet line, the state. */
export function StatusList({
  rows,
  next,
  fill,
}: {
  rows: StatusRow[];
  next?: WidgetId;
  fill?: number;
}) {
  return (
    <CardRows
      next={next}
      fill={fill}
      rows={rows.map((row) => ({
        id: row.id ?? row.label,
        mark: row.icon ? <Tile>{row.icon}</Tile> : undefined,
        title: row.label,
        sub: row.sub,
        href: row.href,
        end: <StatusWord tone={row.tone}>{row.pill}</StatusWord>,
      }))}
    />
  );
}

/** A glyph or a logo at a row's start. */
export function Tile({ children }: { children: ReactNode }) {
  return (
    <span className="bg-foreground/[0.05] text-muted-foreground grid size-8 place-items-center rounded-lg [&_svg]:size-4">
      {children}
    </span>
  );
}
