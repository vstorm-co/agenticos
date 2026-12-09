/** Typed client for Table Views (the backend's per-table `views` resource), on `api-client.ts`. */

import { apiClient } from "./api-client";
import type {
  CalendarRead,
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

/** A calendar view's records whose start or span falls in `[from, to)`, and its layers. */
export function readCalendar(
  tableId: string,
  viewId: string,
  range: { from: string; to: string },
  signal?: AbortSignal,
): Promise<CalendarRead> {
  return apiClient.get<CalendarRead>(`/tables/${tableId}/views/${viewId}/calendar`, {
    params: range,
    signal,
  });
}

/** A timeline view's bars and markers touching `[from, to)`, and its records with no end. */
export function readTimeline(
  tableId: string,
  viewId: string,
  range: { from: string; to: string },
  signal?: AbortSignal,
): Promise<TimelineRead> {
  return apiClient.get<TimelineRead>(`/tables/${tableId}/views/${viewId}/timeline`, {
    params: range,
    signal,
  });
}
