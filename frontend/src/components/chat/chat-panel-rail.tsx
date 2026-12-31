"use client";

import {
  AppWindow,
  BookOpen,
  Clock3,
  Files,
  Gavel,
  Globe,
  ListTodo,
  Monitor,
  Pin,
  Shapes,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { cn } from "@/lib/utils";
import { ROOM_PANELS, useChatWorkspace, type WorkspacePanel } from "./chat-workspace-context";

/** The one picture of each thing a room keeps, wherever it is named. */
export const ROOM_PANEL_ICONS = { tasks: ListTodo, decisions: Gavel, pins: Pin, scheduled: Clock3 };

/** The browser and the computer of this conversation, while there are any. */
export function usePanelScreens() {
  const workspace = useChatWorkspace();
  if (!workspace) return [];
  const { browserId, environmentPanels, openPanel } = workspace;
  return [
    (browserId !== null || environmentPanels.includes("browser")) && {
      panel: "browser" as const,
      Icon: Globe,
    },
    environmentPanels.includes("desktop") && { panel: "desktop" as const, Icon: Monitor },
  ]
    .filter((screen) => screen !== false)
    .map((screen) => ({ ...screen, open: () => openPanel(screen.panel) }));
}

/**
 * Everything that can stand beside this chat, one icon each, along the foot of the
 * panel. Only where the panel is docked: over the chat its header leads back instead.
 */
export function ChatPanelRail({ active }: { active: WorkspacePanel | "sources" }) {
  const t = useTranslations("chat");
  const keeps = useTranslations("rooms.keeps.tab");
  const workspace = useChatWorkspace();
  const openSources = useSourcesPanelStore((state) => state.open);
  const screens = usePanelScreens();
  if (!workspace?.shared) return null;
  const { apps, selectedApp, sources, visuals, room, openPanel, openHome, openVisuals, showApp } =
    workspace;
  const app = selectedApp ?? apps[0];
  const items: { key: string; Icon: LucideIcon; label: string; open: () => void }[] = [
    { key: "files", Icon: Files, label: t("files.title"), open: openHome },
    ...(room
      ? ROOM_PANELS.map((panel) => ({
          key: panel,
          Icon: ROOM_PANEL_ICONS[panel],
          label: keeps(panel),
          open: () => openPanel(panel),
        }))
      : []),
    ...(visuals.length > 0
      ? [{ key: "visuals", Icon: Shapes, label: t("workspace.visuals"), open: openVisuals }]
      : []),
    ...screens.map(({ panel, Icon, open }) => ({
      key: panel,
      Icon,
      label: t(`workspace.${panel}`),
      open,
    })),
    ...(app
      ? [{ key: "apps", Icon: AppWindow, label: t("workspace.apps"), open: () => showApp(app.id) }]
      : []),
    ...(sources.length > 0
      ? [
          {
            key: "sources",
            Icon: BookOpen,
            label: t("sourcesHeading"),
            open: () => openSources([...sources]),
          },
        ]
      : []),
  ];
  // One place to be is not a choice.
  if (items.length < 2) return null;
  return (
    <nav
      aria-label={t("workspace.title")}
      className="hidden shrink-0 items-center justify-center gap-1 px-3 pt-1 pb-3 @min-[880px]/sources-layout:flex"
    >
      {items.map(({ key, Icon, label, open }) => (
        <button
          key={key}
          type="button"
          aria-label={label}
          title={label}
          aria-current={key === active || undefined}
          onClick={open}
          className={cn(
            "text-muted-foreground hover:bg-foreground/5 hover:text-foreground focus-visible:ring-ring grid size-9 place-items-center rounded-xl transition-colors outline-none focus-visible:ring-2",
            key === active && "bg-foreground/10 text-foreground",
          )}
        >
          <Icon className="size-[18px]" aria-hidden />
        </button>
      ))}
    </nav>
  );
}
