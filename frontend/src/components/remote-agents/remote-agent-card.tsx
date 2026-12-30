"use client";

import { RowActions } from "@/components/ui/row-actions";
import { KeyRound, RefreshCw, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { ResourceCard, ResourceCardDescription, ResourceCardHeader } from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { seedPastel } from "@/lib/avatar-blob";
import type { ExternalAgent } from "@/types/external-agents";
import { badgeVariants } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/** How many of its skills a card names before it only counts the rest. */
const SKILLS = 3;

/**
 * Another company's agent, drawn like one of this organization's own: a face, a
 * name, what it says it does, and the host the work goes to.
 */
export function RemoteAgentCard({
  agent,
  host,
  refreshing,
  onRefresh,
  onRemove,
}: {
  agent: ExternalAgent;
  host: string;
  refreshing: boolean;
  onRefresh: () => void;
  onRemove: () => void;
}) {
  const t = useTranslations("remoteAgents");
  // An agent with one skill of its own name has nothing to add to its title.
  const skills = agent.skills.filter((skill) => skill.name !== agent.name);
  const more = skills.length - SKILLS;
  return (
    <ResourceCard className="min-h-60">
      <PreviewBand
        tint={seedPastel(agent.id)}
        chip={
          agent.secret_id !== null && (
            <PreviewChip>
              <span className="inline-flex items-center gap-1.5">
                <KeyRound className="size-3" aria-hidden />
                {t("withKey")}
              </span>
            </PreviewChip>
          )
        }
      >
        <span className="grid h-full place-items-center">
          <span className="bg-card text-foreground grid size-16 place-items-center rounded-2xl text-2xl font-semibold">
            {agent.name.slice(0, 1).toUpperCase()}
          </span>
        </span>
      </PreviewBand>
      <ResourceCardHeader>
        <div className="min-w-0">
          <h2 className="line-clamp-2 font-semibold break-words">{agent.name}</h2>
          <p className="text-muted-foreground truncate text-sm">{t("answersOn", { host })}</p>
        </div>
      </ResourceCardHeader>
      {agent.description && (
        <ResourceCardDescription className="mt-1.5 mb-0 line-clamp-2 flex-none">
          {agent.description}
        </ResourceCardDescription>
      )}
      <div className="mt-auto flex items-end justify-between gap-2 pt-4">
        <ul className="flex min-w-0 flex-wrap gap-1.5">
          {skills.slice(0, SKILLS).map((skill) => (
            <li
              key={skill.id}
              title={skill.description}
              className={cn(badgeVariants(), "block max-w-40 truncate")}
            >
              {skill.name}
            </li>
          ))}
          {more > 0 && (
            <li
              title={skills
                .slice(SKILLS)
                .map((skill) => skill.name)
                .join(", ")}
              className="text-muted-foreground px-1 py-0.5 text-xs tabular-nums"
            >
              {`+${more}`}
            </li>
          )}
        </ul>
        {agent.can_manage && (
          <RowActions
            name={agent.name}
            actions={[
              {
                key: "refresh",
                label: t("refresh"),
                icon: RefreshCw,
                disabled: refreshing,
                onSelect: onRefresh,
              },
              {
                key: "remove",
                label: t("remove"),
                icon: Trash2,
                destructive: true,
                onSelect: onRemove,
              },
            ]}
          />
        )}
      </div>
    </ResourceCard>
  );
}
