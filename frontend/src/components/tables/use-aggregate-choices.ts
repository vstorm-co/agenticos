"use client";

import { useState } from "react";

import { AGGREGATE_KINDS, type AggregateKind } from "./aggregates";

/** Each column's chosen aggregate, by the column's view key (its id, or a system field's name). */
export type AggregateChoices = Readonly<Record<string, AggregateKind>>;

function storageKey(tableId: string, viewId: string): string {
  return `agenticos:table-aggregates:${tableId}:${viewId}`;
}

function isKind(value: unknown): value is AggregateKind {
  return AGGREGATE_KINDS.some((kind) => kind === value);
}

/** What this browser remembers for a view; anything it cannot read is no choice at all. */
function stored(key: string): AggregateChoices {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) ?? "{}");
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return {};
    return Object.fromEntries(Object.entries(parsed).filter(([, kind]) => isKind(kind)));
  } catch {
    // Storage blocked, or a value edited by hand: every column starts on "Calculate".
    return {};
  }
}

/**
 * The aggregate each column's footer shows, remembered per table and view in
 * this browser.
 *
 * Per browser rather than in the saved view: a view's `config` is a closed
 * schema on the server (`TableViewConfig` forbids unknown fields), so keeping
 * it there would take a backend schema change. A footer total is also a
 * reader's glance rather than part of what a view selects - two people sharing
 * one view may each want a different figure at the bottom.
 */
export function useAggregateChoices(
  tableId: string,
  viewId: string,
): { choices: AggregateChoices; choose: (columnKey: string, kind: AggregateKind | null) => void } {
  const key = storageKey(tableId, viewId);
  const [state, setState] = useState(() => ({ key, choices: stored(key) }));
  // Re-read during render when the view changes, so a switch never paints one
  // frame of the previous view's footer.
  const current = state.key === key ? state : { key, choices: stored(key) };
  if (current !== state) setState(current);

  const choose = (columnKey: string, kind: AggregateKind | null) => {
    const rest = Object.entries(current.choices).filter(([column]) => column !== columnKey);
    const choices: AggregateChoices = Object.fromEntries(
      kind === null ? rest : [...rest, [columnKey, kind]],
    );
    try {
      localStorage.setItem(key, JSON.stringify(choices));
    } catch {
      // Storage blocked: the choice holds for as long as the page stays open.
    }
    setState({ key, choices });
  };

  return { choices: current.choices, choose };
}
