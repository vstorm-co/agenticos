/** Typed client for Table Views (the backend's per-table `views` resource), on `api-client.ts`. */

import { apiClient } from "./api-client";
import type {
  CalendarRead,
  RecordFilter,
  SprintComplete,
  SprintCompleteResult,
  SprintRead,
  TableViewCreate,
  TableViewList,
  TableViewRead,
  TableViewUpdate,
  TimelineRead,
  ViewKind,
} from "@/types/tables";

/**
 * The views the console's picker offers for one kind: the largest page the
 * server answers, the caller's own first, narrowed by the server rather than
 * after the fact - a page shared by every kind could leave a tab's own views
 * off it. More than that many of one kind offers the first 100.
 */
const VIEW_PAGE_LIMIT = 100;

export function listViews(tableId: string, kind?: ViewKind): Promise<TableViewList> {
  const params: Record<string, string> = { limit: String(VIEW_PAGE_LIMIT) };
  if (kind) params.kind = kind;
  return apiClient.get<TableViewList>(`/tables/${tableId}/views`, { params });
}

export function createView(tableId: string, data: TableViewCreate): Promise<TableViewRead> {
  return apiClient.post<TableViewRead>(`/tables/${tableId}/views`, data);
}

export function updateView(
  tableId: string,
  viewId: string,
  data: TableViewUpdate,
): Promise<TableViewRead> {
  return apiClient.patch<TableViewRead>(`/tables/${tableId}/views/${viewId}`, data);
}

export function deleteView(tableId: string, viewId: string): Promise<void> {
  return apiClient.delete<void>(`/tables/${tableId}/views/${viewId}`);
}

/**
 * The filters and search on screen, which replace a view's saved ones in its read,
 * so a change not yet saved to the view narrows what it shows too.
 */
export interface WorkingQuery {
  filters: RecordFilter[];
  search: string | null;
}

function workingParams(working?: WorkingQuery): Record<string, string> {
  if (!working) return {};
  return { filters: JSON.stringify(working.filters), search: working.search ?? "" };
}

/** A calendar view's records whose start or span falls in `[from, to)`, and its layers. */
export function readCalendar(
  tableId: string,
  viewId: string,
  range: { from: string; to: string },
  signal?: AbortSignal,
  working?: WorkingQuery,
): Promise<CalendarRead> {
  return apiClient.get<CalendarRead>(`/tables/${tableId}/views/${viewId}/calendar`, {
    params: { ...range, ...workingParams(working) },
    signal,
  });
}

/** A timeline view's bars and markers touching `[from, to)`, and its records with no end. */
export function readTimeline(
  tableId: string,
  viewId: string,
  range: { from: string; to: string },
  signal?: AbortSignal,
  working?: WorkingQuery,
): Promise<TimelineRead> {
  return apiClient.get<TimelineRead>(`/tables/${tableId}/views/${viewId}/timeline`, {
    params: { ...range, ...workingParams(working) },
    signal,
  });
}

/** Where a sprint board's sprint running on `on` stands, its days ending in `timeZone`. */
export function readSprint(
  tableId: string,
  viewId: string,
  on: string,
  timeZone: string,
  signal?: AbortSignal,
): Promise<SprintRead> {
  return apiClient.get<SprintRead>(`/tables/${tableId}/views/${viewId}/sprint`, {
    params: { on, time_zone: timeZone },
    signal,
  });
}

/** Move a sprint's unfinished records on, each against the revision it was read at. */
export function completeSprint(
  tableId: string,
  viewId: string,
  data: SprintComplete,
): Promise<SprintCompleteResult> {
  return apiClient.post<SprintCompleteResult>(
    `/tables/${tableId}/views/${viewId}/sprint/complete`,
    data,
  );
}
