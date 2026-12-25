import { z } from "zod";

import { apiClient } from "@/lib/api-client";

const tableViewerSchema = z.object({
  user_id: z.string().min(1),
  name: z.string(),
  has_avatar: z.boolean(),
  avatar_color: z.number().nullable(),
  record_id: z.string().nullable(),
  column_id: z.string().nullable(),
});

/** Somebody with a table open in the console, and the record and cell they are on. */
export type TableViewer = z.infer<typeof tableViewerSchema>;

const tableViewerListSchema = z.object({ items: z.array(tableViewerSchema) });

/**
 * Who has the table open, most recently active first, the reader included (#3902).
 * Read like the table itself: a 404 for a table the reader may not open.
 */
export async function fetchTableViewers(tableId: string): Promise<TableViewer[]> {
  const answer = await apiClient.get<unknown>(`/tables/${encodeURIComponent(tableId)}/viewers`);
  return tableViewerListSchema.parse(answer).items;
}
