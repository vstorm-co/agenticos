"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { previewSchema } from "@/lib/tables-api";
import type { SchemaUpdate } from "@/types/tables";

/**
 * What `change` would do to the values of each column it retypes, or nothing
 * while `change` is `null` - no column changes type. A save refused because the
 * values to empty changed since (`saveError`) reads the preview again, so the
 * person confirms what is there now.
 */
export function useSchemaPreview(
  tableId: string,
  change: SchemaUpdate | null,
  saveError: unknown = null,
) {
  const query = useQuery({
    queryKey: qk.tables.schemaPreview(tableId, change),
    queryFn: ({ signal }) => previewSchema(tableId, change as SchemaUpdate, signal),
    enabled: change !== null,
  });
  const stale = saveError instanceof ApiError && saveError.code === LOSSES_CHANGED;
  const { refetch } = query;
  useEffect(() => {
    if (stale) void refetch();
  }, [stale, saveError, refetch]);
  return query;
}

const LOSSES_CHANGED = "TYPE_CHANGE_LOSSES_CHANGED";
