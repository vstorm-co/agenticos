"use client";

import { useEffect } from "react";

/**
 * Tells the page which cards a tab shows, in order, whenever that changes, so the
 * detail panel steps through what the reader sees. Renders nothing.
 */
export function ReportOrder({
  refs,
  title = "",
  onOrder,
}: {
  refs: readonly string[];
  title?: string;
  onOrder?: (refs: string[], title: string) => void;
}) {
  const key = refs.join(",");
  useEffect(() => {
    onOrder?.(key === "" ? [] : key.split(","), title);
  }, [key, title, onOrder]);
  return null;
}
