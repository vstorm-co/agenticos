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
import { ChatWorkspaceTabs, WORKSPACE_RAIL } from "./chat-workspace-tabs";

interface FrameProps {
  panel?: "preview" | "browser" | "desktop" | "files" | "apps" | RoomPanel;
  environment?: boolean;
  contained?: boolean;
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
  const visible = !workspace.shared || (workspace.activePanel === kind && selected);
  const id = workspace.shared
    ? `${workspace.id}-panel-${kind}${kind === "browser" && !visible ? (environment ? "-environment-hidden" : "-activity-hidden") : ""}`
    : ownId;
  const style: CSSProperties & { "--browser-panel-width": string } = {
    "--browser-panel-width": `${width}%`,
    display: visible ? undefined : "none",
  };
  return (
    <aside
      ref={panel}
      id={id}
      role={workspace.shared ? "tabpanel" : undefined}
      aria-label={
        isRoomPanel(kind)
          ? keeps(kind)
          : t(
              kind === "browser"
                ? "browserHeading"
                : kind === "desktop"
                  ? "environmentView.desktopTitle"
                  : kind === "preview"
                    ? "workspace.preview"
                    : kind === "apps"
                      ? "workspace.apps"
                      : "files.title",
            )
      }
      aria-labelledby={workspace.shared ? `${workspace.id}-tab-${kind}` : undefined}
      inert={!visible}
      data-workspace-panel={kind}
      data-native-browser-blocked={kind !== "browser" && visible ? "" : undefined}
      style={style}
      className={cn(
        "bg-background inset-0 z-50 flex min-h-0 min-w-0 flex-col",
        workspace.shared && workspace.arriving && visible && "workspace-arrive",
        contained ? "absolute" : "fixed",
        // Only a viewport-sized frame leaves the console's safe area.
        !contained && FULLSCREEN_SAFE,
        !contained && workspace.shared && "md:absolute md:p-0",
        !contained && !workspace.shared && "@min-[900px]/browser-layout:p-0",
        workspace.shared && visible && WORKSPACE_RAIL,
        !contained &&
          "@min-[900px]/browser-layout:relative @min-[900px]/browser-layout:inset-auto @min-[900px]/browser-layout:z-20 @min-[900px]/browser-layout:h-full @min-[900px]/browser-layout:w-(--browser-panel-width) @min-[900px]/browser-layout:shrink-0 @min-[900px]/browser-layout:border-l",
      )}
    >
      {!contained && (
        <ChatPanelResize
          label={t("workspace.resize")}
          controls={id}
          width={width}
          onWidthChange={setWidth}
          getBounds={() => panel.current?.parentElement?.getBoundingClientRect()}
          className="hover:bg-foreground/10 focus-visible:bg-foreground/10 absolute inset-y-0 left-0 z-30 hidden w-3 -translate-x-1/2 cursor-col-resize touch-none bg-transparent focus-visible:outline-none @min-[900px]/browser-layout:block"
        />
      )}
      {visible && <ChatWorkspaceTabs panel={kind} />}
      {children}
    </aside>
  );
}
