"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import type { FilePanel, FilePreview } from "@/components/files/file-result-card";
import { useAuthStore } from "@/stores/auth-store";
import { useFilePreviewStore } from "@/stores/file-preview-store";
import { useOrgStore } from "@/stores/org-store";
import { useResponsiveChatShell } from "@/components/layout/responsive-chat-shell";
import type { SourceItem } from "@/lib/chat-sources";
import type { ChatApp } from "./chat-apps";
import type { ChatVisual } from "./chat-visuals";
import { useMainChat } from "./main-chat-context";

import { CHAT_PANEL_INITIAL_WIDTH, ROOM_PANEL_INITIAL_WIDTH } from "./chat-panel-resize";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";

/** What a room keeps beside its messages, each in a tab of its own. */
export const ROOM_PANELS = ["tasks", "decisions", "pins", "scheduled"] as const;
export type RoomPanel = (typeof ROOM_PANELS)[number];
export const isRoomPanel = (panel: string | null): panel is RoomPanel =>
  ROOM_PANELS.some((one) => one === panel);

export type WorkspacePanel = "visuals" | "browser" | "desktop" | "files" | "apps" | RoomPanel;
export type WorkspaceEnvironment = "browser" | "desktop";
const NO_SOURCES: readonly SourceItem[] = [];
const NO_VISUALS: readonly ChatVisual[] = [];
const NO_ENVIRONMENTS: readonly WorkspaceEnvironment[] = [];
type Selection = { id: string } | null;

interface Workspace {
  id: string;
  shared: boolean;
  /** A room, whose tasks, decisions, pins and waiting messages are tabs too. */
  room: boolean;
  activePanel: WorkspacePanel | null;
  lastPanel: WorkspacePanel | null;
  /** The workspace opened from closed, rather than moved between its panels. */
  arriving: boolean;
  /** A room's thread is open. The workspace takes its place, and closing gives it back. */
  thread: boolean;
  setThread: (open: boolean) => void;
  /** Close whatever stands over the thread. */
  showThread: () => void;
  environment: WorkspaceEnvironment | null;
  environmentPanels: readonly WorkspaceEnvironment[];
  openEnvironment: (kind: WorkspaceEnvironment, from?: HTMLElement | null) => void;
  openPanel: (panel: WorkspacePanel, from?: HTMLElement | null) => void;
  /** The first page of the panel, whatever was read in it. */
  openHome: () => void;
  /** Counts the times it was asked for, so an open file gives way to the list. */
  homeRequest: number;
  /** All this conversation read, for the panel that lists it. */
  sources: readonly SourceItem[];
  /** The agent somebody opened the panel about, until it closes. */
  shownAgent: string | null;
  showAgent: (id: string, from?: HTMLElement | null) => void;
  close: () => void;
  browserId: string | null;
  filePanel: FilePanel | null;
  apps: readonly ChatApp[];
  selectedApp?: ChatApp;
  showApp: (id: string, from?: HTMLElement) => void;
  /** The finished drawings of this conversation, newest first. */
  visuals: readonly ChatVisual[];
  /** The drawing that is open; none while the panel lists them. */
  selection: Selection;
  showVisual: (id: string) => void;
  /** The list of drawings, whichever was open. */
  openVisuals: () => void;
  release: (id: string) => void;
  slot: HTMLElement | null;
  setSlot: (slot: HTMLElement | null) => void;
  width: number;
  /** Null gives the panel its first width back. */
  setWidth: (width: number | null) => void;
  desktopPinned: boolean;
  setDesktopPinned: (pinned: boolean) => void;
}

const Context = createContext<Workspace | null>(null);

/** Scope the selected visual to this conversation, including embedded chats. */
export function ChatWorkspaceProvider({
  children,
  conversationId = null,
  shared = false,
  room = false,
  apps = [],
  sources = NO_SOURCES,
  visuals = NO_VISUALS,
  environmentPanels = NO_ENVIRONMENTS,
}: {
  children: ReactNode;
  conversationId?: string | null;
  shared?: boolean;
  room?: boolean;
  apps?: readonly ChatApp[];
  sources?: readonly SourceItem[];
  visuals?: readonly ChatVisual[];
  environmentPanels?: readonly WorkspaceEnvironment[];
}) {
  const id = useId();
  const mainChat = useMainChat();
  const shell = useResponsiveChatShell();
  const setWorkspaceOpen = shell?.setWorkspaceOpen;
  const opener = useRef<HTMLElement | null>(null);
  const rememberOpener = useCallback((from?: HTMLElement | null) => {
    const focused = from ?? document.activeElement;
    if (
      focused instanceof HTMLElement &&
      !focused.closest(
        '[role="tablist"], [data-workspace-panel], [data-visual-workspace="docked"], [data-visual-workspace="fullscreen"]',
      )
    )
      opener.current = focused;
  }, []);
  const [selection, setSelection] = useState<Selection>(null);
  const [environment, setEnvironment] = useState<WorkspaceEnvironment | null>(null);
  const [browserEnvironment, setBrowserEnvironment] = useState(false);
  const browserId = useBrowserPanelStore((state) => state.openCallId);
  const browserRequest = useBrowserPanelStore((state) => state.openRequest);
  const automaticBrowser = useBrowserPanelStore((state) => state.automatic);
  const closeBrowser = useBrowserPanelStore((state) => state.close);
  useLayoutEffect(() => {
    if (browserId !== null && !automaticBrowser) rememberOpener();
  }, [browserRequest, browserId, automaticBrowser, rememberOpener]);
  const browserConversation = useRef(conversationId);
  useLayoutEffect(() => {
    const previous = browserConversation.current;
    browserConversation.current = conversationId;
    // Reset before the new conversation's auto-open effects inspect the store.
    // A draft receiving its first id still owns the same browser.
    if (previous !== null && previous !== conversationId) {
      opener.current = null;
      closeBrowser();
    }
  }, [conversationId, closeBrowser]);
  const sourcesOpen = useSourcesPanelStore((state) => state.isOpen);
  const closeSources = useSourcesPanelStore((state) => state.close);
  const [activePanel, setActivePanel] = useState<WorkspacePanel | null>(
    browserId ? "browser" : null,
  );
  const [lastPanel, setLastPanel] = useState<WorkspacePanel | null>(null);
  // Opening from closed slides the panel in; a switch between its tabs, Sources
  // among them, and a panel already open when the chat loads, do not.
  const standing = activePanel ?? (sourcesOpen ? "sources" : null);
  const [shownPanel, setShownPanel] = useState(standing);
  const [arriving, setArriving] = useState(false);
  const [thread, setThread] = useState(false);
  const [shownAgent, setShownAgent] = useState<string | null>(null);
  if (shownPanel !== standing) {
    setShownPanel(standing);
    if (activePanel === null) setShownAgent(null);
    setArriving(shownPanel === null && !thread);
  }
  const close = useCallback(() => {
    setActivePanel(null);
    requestAnimationFrame(() => {
      if (opener.current?.isConnected) opener.current.focus();
    });
  }, []);
  const showThread = useCallback(() => {
    closeSources();
    setActivePanel(null);
  }, [closeSources]);
  const openPanel = useCallback(
    (panel: WorkspacePanel, from?: HTMLElement | null) => {
      rememberOpener(from);
      closeSources();
      setActivePanel(panel);
      setLastPanel(panel);
      if (panel === "desktop" && environmentPanels.includes(panel)) setEnvironment(panel);
      else if (panel === "browser") {
        if (environmentPanels.includes(panel) && (browserEnvironment || browserId === null))
          setEnvironment(panel);
        else setEnvironment(null);
      }
    },
    [closeSources, rememberOpener, environmentPanels, browserEnvironment, browserId],
  );
  const showAgent = useCallback(
    (agent: string, from?: HTMLElement | null) => {
      setShownAgent(agent);
      openPanel("files", from);
    },
    [openPanel],
  );
  const openEnvironment = useCallback(
    (kind: WorkspaceEnvironment, from?: HTMLElement | null) => {
      rememberOpener(from);
      closeSources();
      setEnvironment(kind);
      if (kind === "browser") setBrowserEnvironment(true);
      setActivePanel(kind);
      setLastPanel(kind);
    },
    [rememberOpener, closeSources],
  );
  // A file from an answer keeps its original reader. A different location in
  // the Files browser can contain a completely different file at that path.
  const owner = useAuthStore((state) => state.sessionOwnerId ?? state.user?.id);
  const org = useOrgStore((state) => state.activeOrgId);
  const closeAttachment = useFilePreviewStore((state) => state.close);
  const [output, setOutput] = useState<{
    preview: FilePreview;
    group?: FilePreview[];
    owner: typeof owner;
    org: typeof org;
  } | null>(null);
  if (output && (owner !== output.owner || org !== output.org)) setOutput(null);
  const group = output?.group;
  const filePanel: FilePanel | null = shared
    ? {
        id: `${id}-panel-files`,
        active: activePanel === "files",
        current: output?.preview ?? null,
        open: (preview, from, group) => {
          closeAttachment();
          setOutput({ preview, group, owner, org });
          openPanel("files", from);
        },
        navigation:
          output && group && group.length > 1
            ? {
                names: group.map(({ file }) => file.path ?? file.name),
                index: group.indexOf(output.preview),
                onSelect: (index) => {
                  const preview = group[index];
                  if (preview) setOutput({ ...output, preview });
                },
              }
            : undefined,
        back: () => setOutput(null),
        close,
      }
    : null;
  const [homeRequest, setHomeRequest] = useState(0);
  const openHome = () => {
    setOutput(null);
    setHomeRequest((count) => count + 1);
    openPanel("files");
    // The button pressed may go with its panel.
    requestAnimationFrame(() => document.getElementById(`${id}-panel-files`)?.focus());
  };
  const [appId, setAppId] = useState<string | null>(null);
  const selectedApp = appId === null ? apps[0] : apps.find((app) => app.id === appId);
  // A refused or interrupted attempt must not look like an earlier success.
  if (appId !== null && !selectedApp) setAppId(null);
  const showApp = useCallback(
    (id: string, from?: HTMLElement) => {
      setAppId(id);
      // An automatic switch while a portaled menu has focus must keep the original opener.
      if (from || activePanel !== "apps") openPanel("apps", from);
    },
    [activePanel, openPanel],
  );
  const showVisual = useCallback(
    (id: string) => {
      rememberOpener();
      closeSources();
      setSelection({ id });
      setActivePanel("visuals");
      setLastPanel("visuals");
    },
    [closeSources, rememberOpener],
  );
  const openVisuals = useCallback(() => {
    setSelection(null);
    openPanel("visuals");
    // The button pressed may go with the drawing it lay on.
    requestAnimationFrame(() => document.getElementById(`${id}-panel-visuals`)?.focus());
  }, [openPanel, id]);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const release = useCallback((id: string) => {
    setSelection((current) => (current?.id === id ? null : current));
  }, []);
  const [chosenWidth, setWidth] = useState<number | null>(null);
  const width = chosenWidth ?? (room ? ROOM_PANEL_INITIAL_WIDTH : CHAT_PANEL_INITIAL_WIDTH);
  const [desktopPinned, setDesktopPinned] = useState(false);
  const [previousBrowserRequest, setPreviousBrowserRequest] = useState(browserRequest);
  const [previousSources, setPreviousSources] = useState(sourcesOpen);
  const [previousConversation, setPreviousConversation] = useState(conversationId);
  if (previousBrowserRequest !== browserRequest) {
    setPreviousBrowserRequest(browserRequest);
    if (
      browserId !== null &&
      (!automaticBrowser || (activePanel === null && !sourcesOpen && !thread))
    )
      setActivePanel("browser");
    if (!automaticBrowser) {
      setEnvironment(null);
      setBrowserEnvironment(false);
    }
  }
  if (activePanel === "browser" && browserId === null && environment !== "browser")
    setActivePanel(null);
  if (activePanel === "apps" && !selectedApp) setActivePanel(null);
  if (activePanel === "visuals" && selection === null && visuals.length === 0) setActivePanel(null);
  if (previousSources !== sourcesOpen) {
    setPreviousSources(sourcesOpen);
    if (sourcesOpen) setActivePanel(null);
  }
  if (previousConversation !== conversationId) {
    setPreviousConversation(conversationId);
    if (previousConversation !== null) {
      setSelection(null);
      setOutput(null);
      setAppId(null);
      setLastPanel(null);
      setEnvironment(null);
      setBrowserEnvironment(false);
      setActivePanel(null);
      setDesktopPinned(false);
    }
  }
  useEffect(() => {
    if (activePanel !== null) closeSources();
  }, [activePanel, closeSources]);
  // Sources stand in the same place, so the lists on the left fold for them too.
  const beside = activePanel !== null || sourcesOpen;
  useLayoutEffect(() => {
    if (!mainChat || !setWorkspaceOpen) return;
    setWorkspaceOpen(beside);
    return () => setWorkspaceOpen(false);
  }, [mainChat, setWorkspaceOpen, beside]);
  return (
    <Context.Provider
      value={{
        id,
        shared,
        room,
        activePanel,
        lastPanel,
        arriving,
        thread,
        setThread,
        showThread,
        environment,
        environmentPanels,
        openEnvironment,
        openPanel,
        openHome,
        homeRequest,
        sources,
        shownAgent,
        showAgent,
        close,
        browserId,
        selection,
        filePanel,
        apps,
        selectedApp,
        showApp,
        visuals,
        showVisual,
        openVisuals,
        release,
        slot,
        setSlot,
        width,
        setWidth,
        desktopPinned,
        setDesktopPinned,
      }}
    >
      {children}
    </Context.Provider>
  );
}

/** Standalone/shared transcripts still get a workspace when no chat layout hosts one. */
export function ChatWorkspaceBoundary({
  children,
  conversationId,
}: {
  children: ReactNode;
  conversationId?: string | null;
}) {
  const workspace = useContext(Context);
  return workspace ? (
    children
  ) : (
    <ChatWorkspaceProvider conversationId={conversationId}>{children}</ChatWorkspaceProvider>
  );
}

export function useVisualWorkspace(id: string) {
  const workspace = useRequiredChatWorkspace();
  const { release } = workspace;
  useEffect(() => () => release(id), [release, id]);
  return {
    ...workspace,
    open: workspace.activePanel === "visuals" && workspace.selection?.id === id,
    show: () => workspace.showVisual(id),
  };
}

export function useChatWorkspace() {
  return useContext(Context);
}

export function useRequiredChatWorkspace() {
  const workspace = useChatWorkspace();
  // i18n-exempt: invalid component composition is a programmer error
  if (workspace === null) throw new Error("A workspace requires ChatWorkspaceProvider");
  return workspace;
}

/** Reserve room beside the whole chat, including its composer, on wide layouts. */
export function VisualWorkspaceSlot() {
  const workspace = useContext(Context);
  const setSlot = workspace?.setSlot;
  const ref = useCallback((node: HTMLDivElement | null) => setSlot?.(node), [setSlot]);
  if (!workspace?.selection || workspace.activePanel !== "visuals") return null;
  return (
    <div
      ref={ref}
      data-visual-workspace-slot
      aria-hidden
      style={{ width: `${workspace.width}%` }}
      className="my-2 mr-2 hidden h-[calc(100%-1rem)] min-w-0 shrink-0 @min-[880px]/visual-layout:block"
    />
  );
}
