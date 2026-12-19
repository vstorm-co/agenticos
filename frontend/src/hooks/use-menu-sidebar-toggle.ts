"use client";

import { useEffect } from "react";

import { useSidebarStore } from "@/stores";

/** Sent by the macOS app's View → Toggle Sidebar (⌃⌘S, `desktop/src-tauri/src/lib.rs`). */
export const TOGGLE_SIDEBAR_EVENT = "agenticos:toggle-sidebar";

/**
 * Answer the app menu's Toggle Sidebar the way the column's own button does:
 * collapse or expand the column, or, where the window is too narrow to keep a
 * column (`automatic`), open the drawer instead. Where the chat prefers the
 * rail (`preferRail`), the chat's own remembered choice is what the column is
 * drawn from, so that is the one to flip.
 */
export function useMenuSidebarToggle(automatic: boolean, preferRail: boolean): void {
  useEffect(() => {
    const toggle = () => {
      const store = useSidebarStore.getState();
      if (automatic) store.open();
      else if (preferRail) store.toggleChatNavigation();
      else store.toggleCollapsed();
    };
    window.addEventListener(TOGGLE_SIDEBAR_EVENT, toggle);
    return () => window.removeEventListener(TOGGLE_SIDEBAR_EVENT, toggle);
  }, [automatic, preferRail]);
}
