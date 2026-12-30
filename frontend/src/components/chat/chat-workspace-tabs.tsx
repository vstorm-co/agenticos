"use client";

import { AppIcon } from "@/components/icons/product-icons";
import {
  ArrowLeft,
  Clock3,
  FolderOpen,
  Gavel,
  Globe,
  ListTodo,
  MessagesSquare,
  Monitor,
  PanelRightClose,
  Pin,
  Shapes,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { IconButton, IconTooltip } from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";
import {
  isRoomPanel,
  ROOM_PANELS,
  useChatWorkspace,
  type WorkspacePanel,
} from "./chat-workspace-context";

const PANELS = [...ROOM_PANELS, "apps", "visuals", "browser", "desktop", "files"] as const;
const ICONS = {
  tasks: ListTodo,
  decisions: Gavel,
  pins: Pin,
  scheduled: Clock3,
  apps: AppIcon,
  visuals: Shapes,
  browser: Globe,
  desktop: Monitor,
  files: FolderOpen,
};

/** The phone tab bar participates in layout. Only the desktop rail overlays the frame. */
export const WORKSPACE_RAIL = "md:pr-13";

/** Up and Down move along the rail; Left and Right too, as a tab list's arrows do. */
const RAIL_STEPS: Readonly<Record<string, number>> = {
  ArrowUp: -1,
  ArrowLeft: -1,
  ArrowDown: 1,
  ArrowRight: 1,
};

/** Keep the same tabs and preview mounted when rotating or resizing the window. */
export function ChatWorkspaceTabs({ panel }: { panel: WorkspacePanel }) {
  const t = useTranslations("chat.workspace");
  const keeps = useTranslations("rooms.keeps.tab");
  const nav = useTranslations("nav");
  const threadText = useTranslations("chat.thread");
  const phone = usePhoneLayout();
  const workspace = useChatWorkspace();
  if (!workspace?.shared || workspace.activePanel !== panel) return null;
  const available = PANELS.filter((one) =>
    isRoomPanel(one)
      ? workspace.room
      : one === "apps"
        ? workspace.apps.length > 0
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
      className="border-foreground/10 md:bg-muted/25 z-40 flex shrink-0 items-center gap-1 max-md:order-last max-md:border-t max-md:px-2 max-md:py-1 md:absolute md:inset-y-0 md:right-0 md:w-13 md:flex-col md:border-l md:py-2"
    >
      {phone ? (
        <button
          type="button"
          className="pressable-control text-muted-foreground active:bg-accent flex min-h-11 min-w-11 shrink-0 flex-col items-center justify-center gap-0.5 rounded-xl px-2 text-xs font-medium"
          aria-label={`${nav("chat")} · ${t("close")}`}
          onClick={workspace.close}
        >
          <ArrowLeft className="size-[18px]" aria-hidden />
          {nav("chat")}
        </button>
      ) : (
        <IconTooltip label={t("close")}>
          <IconButton
            className="touch-hit mb-1 size-10 shrink-0"
            aria-label={t("close")}
            onClick={workspace.close}
          >
            <PanelRightClose />
          </IconButton>
        </IconTooltip>
      )}
      {workspace.thread && (
        <IconTooltip label={threadText("back")}>
          <button
            type="button"
            aria-label={threadText("back")}
            onClick={workspace.showThread}
            className="text-muted-foreground hover:bg-foreground/5 hover:text-foreground focus-visible:ring-ring flex shrink-0 items-center justify-center rounded-xl transition-colors focus-visible:ring-2 focus-visible:outline-none max-md:min-h-11 max-md:min-w-14 max-md:flex-col max-md:gap-0.5 md:size-10 md:rounded-lg"
          >
            <MessagesSquare className="size-[18px]" aria-hidden />
            {phone && <span className="text-xs font-medium">{threadText("title")}</span>}
          </button>
        </IconTooltip>
      )}
      <div
        role="tablist"
        tabIndex={-1}
        aria-label={t("title")}
        aria-orientation={phone ? "horizontal" : "vertical"}
        data-tour="chat-workspace-tabs"
        className="border-foreground/10 flex min-w-0 items-center gap-1 max-md:flex-1 max-md:border-s max-md:ps-1 md:flex-col"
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
          const label = isRoomPanel(one) ? keeps(one) : t(one);
          return (
            <IconTooltip key={one} label={label}>
              <button
                type="button"
                role="tab"
                id={`${workspace.id}-tab-${one}`}
                aria-controls={`${workspace.id}-panel-${one}`}
                aria-selected={selected}
                aria-label={label}
                tabIndex={selected ? 0 : -1}
                // The open tab closes the panel, as a toolbar toggle does.
                onClick={() => (selected ? workspace.close() : workspace.openPanel(one))}
                className={cn(
                  "focus-visible:ring-ring flex min-w-0 items-center justify-center rounded-xl transition-colors focus-visible:ring-2 focus-visible:outline-none max-md:min-h-11 max-md:flex-1 max-md:flex-col max-md:gap-0.5 md:size-10 md:rounded-lg",
                  selected
                    ? "bg-accent text-foreground md:bg-foreground md:text-background"
                    : "text-muted-foreground hover:bg-foreground/5 hover:text-foreground",
                )}
              >
                <Icon className="size-[18px]" aria-hidden />
                {phone && <span className="max-w-full truncate text-xs font-medium">{label}</span>}
              </button>
            </IconTooltip>
          );
        })}
      </div>
    </nav>
  );
}
