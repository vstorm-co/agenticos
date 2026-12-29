"use client";

import type { ReactNode } from "react";
import { createPortal } from "react-dom";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { usePageToolbarSlot } from "./page-toolbar-slot";

/**
 * What belongs to a page's own content but stands on its header's line: tabs,
 * search and filters. Drawn in place on a phone, and where there is no header.
 */
export function PageToolbar({ children }: { children: ReactNode }) {
  const slot = usePageToolbarSlot();
  const phone = usePhoneLayout();
  return slot && !phone ? createPortal(children, slot) : children;
}
