import type { Uuid } from "@/lib/workflows/types";

import type { SourceCandidate } from "./bindings";

/**
 * One row of the data picker: a step, one of its ports when it has several, a
 * field inside, or a group - the row a field's own children hang from when the
 * field itself is not offered (an object that does not fit, holding a field that
 * does). Only a row with a `candidate` can be picked.
 */
export interface SourceRow {
  /** Unique in the picker: `step`, `step/port`, `step/port/field/path`, or the candidate's key. */
  id: string;
  kind: "step" | "port" | "group" | "field" | "whole";
  /** What the row says: the step's name, the port's label, or the last field name. */
  label: string;
  /** The field's path with dots, empty above the fields. */
  path: string;
  candidate: SourceCandidate | null;
  children: SourceRow[];
}

/**
 * The picker's tree from the flat candidates, in their order: each step, then -
 * only for a step with several ports - each port, then the whole output and the
 * fields nested by their paths.
 */
export function buildSourceTree(
  candidates: readonly SourceCandidate[],
  names: ReadonlyMap<Uuid, string>,
): SourceRow[] {
  const steps = new Map<Uuid, SourceRow>();
  const ports = new Map<Uuid, Set<string>>();
  for (const candidate of candidates) {
    const known = ports.get(candidate.nodeId) ?? new Set<string>();
    known.add(candidate.port);
    ports.set(candidate.nodeId, known);
  }
  const rows = new Map<string, SourceRow>();
  for (const candidate of candidates) {
    let step = steps.get(candidate.nodeId);
    if (step === undefined) {
      step = {
        id: candidate.nodeId,
        kind: "step",
        label: names.get(candidate.nodeId) ?? candidate.nodeLabel,
        path: "",
        candidate: null,
        children: [],
      };
      steps.set(candidate.nodeId, step);
    }
    const portId = `${candidate.nodeId}/${candidate.port}`;
    let parent = step;
    if ((ports.get(candidate.nodeId)?.size ?? 0) > 1) {
      let port = rows.get(portId);
      if (port === undefined) {
        port = {
          id: portId,
          kind: "port",
          label: candidate.portLabel,
          path: "",
          candidate: null,
          children: [],
        };
        rows.set(portId, port);
        step.children.push(port);
      }
      parent = port;
    }
    if (candidate.fieldPath.length === 0) {
      parent.children.push({
        id: candidate.key,
        kind: "whole",
        label: "",
        path: "",
        candidate,
        children: [],
      });
      continue;
    }
    candidate.fieldPath.forEach((segment, index) => {
      const path = candidate.fieldPath.slice(0, index + 1);
      const id = `${portId}/${path.join("/")}`;
      const last = index === candidate.fieldPath.length - 1;
      let row = rows.get(id);
      if (row === undefined) {
        row = {
          id,
          kind: last ? "field" : "group",
          label: segment,
          path: path.join("."),
          candidate: last ? candidate : null,
          children: [],
        };
        rows.set(id, row);
        parent.children.push(row);
      } else if (last) {
        row.kind = "field";
        row.candidate = candidate;
      }
      parent = row;
    });
  }
  return [...steps.values()];
}

/**
 * The rows a filter keeps: a row that matches, the rows below one that matches
 * (the step's name was asked for, so its fields are wanted), and the rows above
 * one that does - which are `open`, so a match is never hidden in a fold.
 */
export function filterSourceTree(
  rows: readonly SourceRow[],
  query: string,
): { rows: SourceRow[]; open: Set<string> } {
  const needle = query.trim().toLowerCase();
  const open = new Set<string>();
  if (needle === "") return { rows: [...rows], open };
  const matches = (row: SourceRow) =>
    row.kind !== "whole" &&
    (row.label.toLowerCase().includes(needle) || row.path.toLowerCase().includes(needle));
  const keep = (row: SourceRow, ancestorMatched: boolean): SourceRow | null => {
    const matched = ancestorMatched || matches(row);
    const children = row.children.flatMap((child) => keep(child, matched) ?? []);
    if (!matched && children.length === 0) return null;
    if (children.length > 0) open.add(row.id);
    return { ...row, children };
  };
  return { rows: rows.flatMap((row) => keep(row, false) ?? []), open };
}
