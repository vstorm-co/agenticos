"use client";

import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";

import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";

interface ChatShellLayout {
  collapseConversations: boolean;
  collapseNavigation: boolean;
  /** The chat's default for a laptop window: navigation as icons, unless somebody widened it there. */
  preferNavigationRail: boolean;
  setWorkspaceOpen: (open: boolean) => void;
}

const NAVIGATION_RAIL_BELOW = 1440;

const Context = createContext<ChatShellLayout | null>(null);

/** Measure outside both sidebars so collapsing one cannot undo its own breakpoint. */
export function ResponsiveChatShell({ children }: { children: ReactNode }) {
  const chat = stripLocale(usePathname()) === "/chat";
  const [shell, setShell] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState<number | null>(null);
  const [workspaceOpen, setWorkspaceOpen] = useState(false);
  useLayoutEffect(() => {
    const element = shell;
    if (!element) return;
    const measure = () => setWidth(element.getBoundingClientRect().width);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [shell]);
  // 900px is the workspace's docking threshold; reserve the widest list,
  // the app column and the main frame's border/inset before giving either up.
  const content = workspaceOpen ? 900 : 600;
  const collapseConversations = chat && width !== null && width < content + 320 + 240 + 10;
  const collapseNavigation = chat && width !== null && width < content + 48 + 240 + 10;
  // Below a wide desktop the full column costs the transcript a sixth of the
  // window to repeat what its icons already say, so the chat starts on the rail.
  const preferNavigationRail = chat && width !== null && width < NAVIGATION_RAIL_BELOW;
  return (
    <Context.Provider
      value={{ collapseConversations, collapseNavigation, preferNavigationRail, setWorkspaceOpen }}
    >
      <div ref={setShell} className="bg-sidebar flex min-h-0 flex-1" data-chat-shell>
        {children}
      </div>
    </Context.Provider>
  );
}

export function useResponsiveChatShell() {
  return useContext(Context);
}
