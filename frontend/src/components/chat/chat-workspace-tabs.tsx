"use client";

import { usePreviewWorkspace } from "./sandbox-preview-context";
import { AppWindow, FolderOpen, Globe, Monitor, PanelRightClose, Shapes } from "lucide-react";
import { useTranslations } from "next-intl";
import { IconButton, IconTooltip } from "@/components/ui";
import { cn } from "@/lib/utils";
import { useChatWorkspace, type WorkspacePanel } from "./chat-workspace-context";

const PANELS = ["visuals", "preview", "browser", "desktop", "files"] as const;
const ICONS = {
  preview: AppWindow,
  visuals: Shapes,
  browser: Globe,
  desktop: Monitor,
  files: FolderOpen,
};

/** Room the rail takes at the panel's right edge, for the content beside it. */
export const WORKSPACE_RAIL = "pr-13";

/** Up and Down move along the rail; Left and Right too, as a tab list's arrows do. */
const RAIL_STEPS: Readonly<Record<string, number>> = {
  ArrowUp: -1,
  ArrowLeft: -1,
  ArrowDown: 1,
  ArrowRight: 1,
};

/**
 * The workspace's tabs as a rail of icons down the panel's right edge, with
 * Close at its foot, so the surface beside it keeps its full height and each
 * panel's own header carries its title and tools. It is laid over the panel,
 * not wrapped around it - a drawing's frame must not remount as the panel
 * opens - so the panel leaves `WORKSPACE_RAIL` of room for it.
 */
export function ChatWorkspaceTabs({ panel }: { panel: WorkspacePanel }) {
  const t = useTranslations("chat.workspace");
  const workspace = useChatWorkspace();
  const previews = usePreviewWorkspace();
  if (!workspace?.shared || workspace.activePanel !== panel) return null;
  const available = PANELS.filter((one) =>
    one === "preview"
      ? previews?.available
      : one === "visuals"
        ? workspace.selection !== null
        : one === "browser"
          ? workspace.browserId !== null || workspace.environmentPanels.includes("browser")
          : one === "desktop"
            ? workspace.environmentPanels.includes("desktop")
            : true,
  );
  return (
    <nav
      aria-label={t("title")}
      data-workspace-rail
      className="bg-muted/25 absolute inset-y-0 right-0 z-40 flex w-13 flex-col items-center gap-1 border-l py-2"
    >
      {/* At the top, where the left column keeps its own collapse: a close at the
          foot of the rail read as closing the chat. The open tab closes it too. */}
      <IconTooltip label={t("close")}>
        <IconButton
          className="touch-hit mb-1 size-10 shrink-0"
          aria-label={t("close")}
          onClick={workspace.close}
        >
          <PanelRightClose />
        </IconButton>
      </IconTooltip>
      <div
        role="tablist"
        tabIndex={-1}
        aria-label={t("title")}
        aria-orientation="vertical"
        data-tour="chat-workspace-tabs"
        className="flex flex-col items-center gap-1"
        onKeyDown={(event) => {
          const step = RAIL_STEPS[event.key];
          const current = available.indexOf(panel);
          const index =
            event.key === "Home"
              ? 0
              : event.key === "End"
                ? available.length - 1
                : step === undefined
                  ? undefined
                  : (current + step + available.length) % available.length;
          const next = index === undefined ? undefined : available[index];
          if (next === undefined) return;
          event.preventDefault();
          workspace.openPanel(next);
          requestAnimationFrame(() =>
            document.getElementById(`${workspace.id}-tab-${next}`)?.focus(),
          );
        }}
      >
        {available.map((one) => {
          const Icon = ICONS[one];
          const selected = panel === one;
          return (
            <IconTooltip key={one} label={t(one)}>
              <button
                type="button"
                role="tab"
                data-tour={one === "preview" ? "chat-preview" : undefined}
                id={`${workspace.id}-tab-${one}`}
                aria-controls={`${workspace.id}-panel-${one}`}
                aria-selected={selected}
                aria-label={t(one)}
                tabIndex={selected ? 0 : -1}
                // The open tab closes the panel, as a toolbar toggle does.
                onClick={() => (selected ? workspace.close() : workspace.openPanel(one))}
                className={cn(
                  "focus-visible:ring-ring flex size-10 items-center justify-center rounded-lg transition-colors focus-visible:ring-2 focus-visible:outline-none",
                  selected
                    ? "bg-foreground text-background"
                    : "text-muted-foreground hover:bg-foreground/5 hover:text-foreground",
                )}
              >
                <Icon className="size-[18px]" aria-hidden />
              </button>
            </IconTooltip>
          );
        })}
      </div>
    </nav>
  );
}
