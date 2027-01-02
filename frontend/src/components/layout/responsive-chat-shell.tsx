"use client";

import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";

import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";

interface ChatShellLayout {
  /** Target for the chat page's existing list inside the phone menu. */
  drawerList: HTMLDivElement | null;
  mountDrawerList: ((element: HTMLDivElement | null) => void) | null;
  collapseConversations: boolean;
  collapseNavigation: boolean;
  /** The chat's default: navigation as icons, unless somebody widened it there. */
  preferNavigationRail: boolean;
  setWorkspaceOpen: (open: boolean) => void;
}

const Context = createContext<ChatShellLayout | null>(null);

/** Measure outside both sidebars so collapsing one cannot undo its own breakpoint. */
export function ResponsiveChatShell({ children }: { children: ReactNode }) {
  const path = stripLocale(usePathname());
  const chat = path === "/chat" || path === "/room";
  const [drawerList, setDrawerList] = useState<HTMLDivElement | null>(null);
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
  // 880px is the workspace's docking threshold, which a 1024px screen still has
  // beside both sidebars' rails; reserve the widest list,
  // the app column and the main frame's border/inset before giving either up.
  const content = workspaceOpen ? 880 : 600;
  const collapseConversations = chat && width !== null && width < content + 320 + 256 + 12;
  const collapseNavigation = chat && width !== null && width < content + 48 + 256 + 12;
  // The chat has its own column of conversations beside the navigation; the
  // full navigation would repeat in words what its icons already say, at the
  // transcript's expense, so the chat starts it on the rail at every width.
  const preferNavigationRail = chat && width !== null;
  return (
    <Context.Provider
      value={{
        drawerList,
        mountDrawerList: path === "/chat" ? setDrawerList : null,
        collapseConversations,
        collapseNavigation,
        preferNavigationRail,
        setWorkspaceOpen,
      }}
    >
      <div
        ref={setShell}
        className="bg-sidebar flex min-h-0 flex-1"
        data-chat-shell
        data-tauri-drag-region
      >
        {children}
      </div>
    </Context.Provider>
  );
}

export function useResponsiveChatShell() {
  return useContext(Context);
}
