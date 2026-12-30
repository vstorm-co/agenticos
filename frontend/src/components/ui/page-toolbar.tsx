"use client";

import type { ReactNode } from "react";
import { createPortal } from "react-dom";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { usePageToolbarSlot } from "./page-toolbar-slot";

/**
 * What belongs to a page's own content but stands on its header's line: tabs,
 * search and filters. Drawn in place on a phone, and where there is no header.
 *
 * `compact`: a few buttons that fit beside a phone's title too, so they do not take
 * a line of their own from the rows.
 */
export function PageToolbar({
  children,
  compact = false,
}: {
  children: ReactNode;
  compact?: boolean;
}) {
  const slot = usePageToolbarSlot();
  const phone = usePhoneLayout();
  return slot && (compact || !phone) ? createPortal(children, slot) : children;
}
