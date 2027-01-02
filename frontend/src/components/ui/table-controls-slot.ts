"use client";

import { createContext, use } from "react";

const Slot = createContext<HTMLElement | null>(null);

/** Set by a page's list: the place beside its search that a phone's table controls draw into. */
export const TableControlsSlot = Slot.Provider;

export function useTableControlsSlot(): HTMLElement | null {
  return use(Slot);
}
