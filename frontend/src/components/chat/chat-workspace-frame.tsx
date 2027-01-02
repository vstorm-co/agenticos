"use client";

import { useId, useRef, type CSSProperties, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";
import { cn } from "@/lib/utils";
import { ChatPanelResize } from "./chat-panel-resize";
import {
  ChatWorkspaceBoundary,
  isRoomPanel,
  useRequiredChatWorkspace,
  type RoomPanel,
} from "./chat-workspace-context";
import { ChatPanelRail } from "./chat-panel-rail";
import { ChatWorkspaceHeader } from "./chat-workspace-header";

interface FrameProps {
  panel?: "browser" | "desktop" | "files" | "apps" | "visuals" | RoomPanel;
  environment?: boolean;
  contained?: boolean;
  /** Its accessible name, where the kind does not give it. */
  label?: string;
  /** What the panel is, where its kind does not say it. */
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** False where what it holds draws a head of its own. */
  header?: boolean;
  /** A list rather than a page: no wider than its rows need. */
  narrow?: boolean;
  children: ReactNode;
}

/** Dock in wide chats, retain console navigation on desktop, and fill the screen on phones. */
export function ChatWorkspaceFrame(props: FrameProps) {
  return (
    <ChatWorkspaceBoundary>
      <Frame {...props} />
    </ChatWorkspaceBoundary>
  );
}

function Frame({
  children,
  panel: kind = "browser",
  contained = false,
  environment = false,
  label,
  title,
  subtitle,
  actions,
  header = true,
  narrow = false,
}: FrameProps) {
  const t = useTranslations("chat");
  const keeps = useTranslations("rooms.keeps.tab");
  const ownId = useId();
  const panel = useRef<HTMLElement>(null);
  const workspace = useRequiredChatWorkspace();
  const { width, setWidth } = workspace;
  const selected =
    kind !== "browser" ||
    (environment ? workspace.environment === "browser" : workspace.environment !== "browser");
  // A browser on its own is there while it is; the files have a button to open and close them.
  const visible =
    (!workspace.shared && kind !== "files") || (workspace.activePanel === kind && selected);
  const id = workspace.shared
    ? `${workspace.id}-panel-${kind}${kind === "browser" && !visible ? (environment ? "-environment-hidden" : "-activity-hidden") : ""}`
    : ownId;
  const style: CSSProperties & { "--browser-panel-width": string } = {
    "--browser-panel-width": narrow ? "min(440px, 38%)" : `${width}%`,
    display: visible ? undefined : "none",
  };
  return (
    <aside
      ref={panel}
      id={id}
      tabIndex={-1}
      aria-label={
        label ??
        (isRoomPanel(kind)
          ? keeps(kind)
          : t(
              kind === "browser"
                ? "browserHeading"
                : kind === "desktop"
                  ? "environmentView.desktopTitle"
                  : kind === "apps" || kind === "visuals"
                    ? `workspace.${kind}`
                    : "files.title",
            ))
      }
      inert={!visible}
      data-workspace-panel={kind}
      data-native-browser-blocked={kind !== "browser" && visible ? "" : undefined}
      style={style}
      className={cn(
        "bg-background inset-0 z-50 flex min-h-0 min-w-0 flex-col outline-none",
        workspace.shared && visible && (workspace.arriving ? "workspace-arrive" : "workspace-swap"),
        contained ? "absolute" : "fixed",
        // Only a viewport-sized frame leaves the console's safe area.
        !contained && FULLSCREEN_SAFE,
        !contained && workspace.shared && "md:absolute md:p-0",
        !contained && !workspace.shared && "@min-[880px]/browser-layout:p-0",
        !contained &&
          "@min-[880px]/browser-layout:bg-panel @min-[880px]/browser-layout:relative @min-[880px]/browser-layout:inset-auto @min-[880px]/browser-layout:z-20 @min-[880px]/browser-layout:my-2 @min-[880px]/browser-layout:mr-2 @min-[880px]/browser-layout:h-[calc(100%-1rem)] @min-[880px]/browser-layout:w-(--browser-panel-width) @min-[880px]/browser-layout:shrink-0 @min-[880px]/browser-layout:rounded-2xl",
      )}
    >
      {!contained && !narrow && (
        <ChatPanelResize
          label={t("workspace.resize")}
          controls={id}
          width={width}
          onWidthChange={setWidth}
          onReset={() => setWidth(null)}
          getBounds={() => panel.current?.parentElement?.getBoundingClientRect()}
          className="hover:bg-foreground/10 focus-visible:bg-foreground/10 absolute inset-y-0 left-0 z-30 hidden w-3 -translate-x-1/2 cursor-col-resize touch-none bg-transparent focus-visible:outline-none @min-[880px]/browser-layout:block"
        />
      )}
      <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden rounded-[inherit]">
        <div data-panel-column className="flex min-h-0 min-w-0 flex-1 flex-col">
          {(workspace.shared || kind === "files") && visible && header && (
            <ChatWorkspaceHeader
              panel={kind}
              title={
                title ??
                (kind === "browser" || kind === "desktop" ? t(`workspace.${kind}`) : undefined)
              }
              subtitle={subtitle}
              actions={actions}
            />
          )}
          {children}
        </div>
        {!contained && visible && <ChatPanelRail active={kind} />}
      </div>
    </aside>
  );
}
