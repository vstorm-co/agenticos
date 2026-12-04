"use client";

import type { ReactNode } from "react";
import { BookOpen, Bot, Eye, FileUp, ListChecks, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { ModelSetupCard } from "@/components/chat/model-setup-card";
import { ProjectIcon, RoutineIcon } from "@/components/icons/product-icons";
import { ChatWelcome } from "@/components/chat/chat-welcome";
import { usePermissions } from "@/hooks/use-permissions";
import { useAuthStore } from "@/stores";
import { Perm, type Permission } from "@/types/permissions";

export interface PageContext {
  path: string;
}

type TileKey = "build" | "documents" | "lookAround" | "recipes" | "tasks" | "routine" | "project";

interface Tile {
  key: TileKey;
  icon: LucideIcon;
  /** What the reader needs to finish what the tile starts; none for an explanation. */
  needs?: Permission;
}

/** For whoever can publish an agent: the Architect's own work. */
const BUILDER_TILES: readonly Tile[] = [
  { key: "build", icon: Bot },
  { key: "documents", icon: FileUp },
  { key: "lookAround", icon: Eye },
  { key: "recipes", icon: BookOpen },
];

/**
 * For everybody else: an agent they built could never be published, so the
 * tiles are what they can see through to the end - their tasks, a routine on
 * an agent they already use, a project for their files and chats.
 */
const MEMBER_TILES: readonly Tile[] = [
  { key: "tasks", icon: ListChecks, needs: Perm.tablesCreate },
  { key: "routine", icon: RoutineIcon, needs: Perm.agentsRun },
  { key: "project", icon: ProjectIcon, needs: Perm.projectsEdit },
  { key: "lookAround", icon: Eye },
];

interface AssistantWelcomeProps {
  greeting: string | null;
  name: string;
  /** The Architect's face, above the greeting. */
  mark: ReactNode;
  page: PageContext | null;
  onPick: (prompt: string) => void;
  setup?: { agentId: string; canConfigure: boolean };
}

/**
 * The AI Architect's empty conversation, drawn as `/chat` draws one (#2075):
 * its face, the greeting, what it does, and up to four ways to start.
 */
export function AssistantWelcome({
  greeting,
  name,
  mark,
  page,
  onPick,
  setup,
}: AssistantWelcomeProps) {
  const t = useTranslations("assistantWidget");
  const person = useAuthStore((state) => state.user?.full_name?.split(" ")[0] ?? null);
  const { can } = usePermissions();

  const prompt = (tile: TileKey) =>
    tile === "lookAround" && page
      ? t("tiles.lookAround.askOnPage", { path: page.path })
      : t(`tiles.${tile}.ask`);

  if (setup)
    return (
      <div className="mx-auto w-full max-w-xl px-3 py-4">
        <div className="mb-4 flex items-center gap-3">
          {mark}
          <p className="text-sm font-medium">{greeting ?? t("greeting", { assistant: name })}</p>
        </div>
        <ModelSetupCard
          agentId={setup.agentId}
          interactive
          canConfigure={setup.canConfigure}
          reply={false}
        />
      </div>
    );

  const builds = can(Perm.agentsEdit) && can(Perm.agentsPublish);
  const tiles = (builds ? BUILDER_TILES : MEMBER_TILES).filter(
    (tile) => tile.needs === undefined || can(tile.needs),
  );
  return (
    <ChatWelcome
      compact
      quiet
      mark={mark}
      title={
        greeting ??
        (person
          ? t("greetingNamed", { person, assistant: name })
          : t("greeting", { assistant: name }))
      }
      lead={builds ? t("welcomeLead") : t("welcomeLeadMember")}
      suggestions={tiles.map(({ key, icon }) => ({
        key,
        icon,
        title: t(`tiles.${key}.label`),
        description: "",
        prompt: prompt(key),
      }))}
      onPick={onPick}
    />
  );
}
