"use client";

import { useQuery } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import { previewSchema } from "@/lib/tables-api";
import type { SchemaUpdate } from "@/types/tables";

/**
 * What `change` would do to the values of each column it retypes, or nothing
 * while `change` is `null` - no column changes type.
 */
export function useSchemaPreview(tableId: string, change: SchemaUpdate | null) {
  return useQuery({
    queryKey: qk.tables.schemaPreview(tableId, change),
    queryFn: ({ signal }) => previewSchema(tableId, change as SchemaUpdate, signal),
    enabled: change !== null,
  });
}
