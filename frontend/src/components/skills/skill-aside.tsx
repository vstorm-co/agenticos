"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, Skeleton } from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { formatDate } from "@/lib/utils";
import type { SkillAgentList, SkillVersionSummary } from "@/types/skill-versions";
import { SkillAsideSection } from "./skill-content";
import { eachAgentOnce } from "./skill-lines";

const AGENTS = 5;
const VERSIONS = 3;

/** The agents that use the skill, by face; the table of their versions is a press away. */
export function SkillUsedBy({
  skillId,
  skillName,
  agents,
  error,
  onAll,
}: {
  skillId: string;
  skillName: string;
  agents: SkillAgentList | undefined;
  error: unknown;
  onAll: () => void;
}) {
  const t = useTranslations("skills.page.aside");
  const tErrors = useTranslations("errors");
  const users = eachAgentOnce(agents?.items ?? []).map((usage) => usage.agent);
  return (
    <SkillAsideSection
      title={t("usedBy")}
      action={
        users.length > 0 && (
          <Button variant="ghost" size="sm" onClick={onAll}>
            {t("all")}
          </Button>
        )
      }
    >
      {error ? (
        <p role="alert" className="text-destructive-ink text-sm">
          {getErrorMessage(error, tErrors)}
        </p>
      ) : agents === undefined ? (
        <Skeleton className="h-10 w-full" />
      ) : users.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("nobody")}</p>
      ) : (
        <ul className="space-y-1">
          {users.slice(0, AGENTS).map((agent) => (
            <li key={agent.id}>
              <Link
                href={ROUTES.AGENT_DETAIL(agent.id)}
                className="hover:bg-accent/50 -mx-2 flex min-h-10 items-center gap-3 rounded-lg px-2 text-sm"
              >
                <AgentAvatar
                  agentId={agent.id}
                  slug={agent.slug}
                  hasAvatar={agent.has_avatar}
                  colorSlot={agent.avatar_color}
                  size="sm"
                />
                <span className="truncate">{agent.name}</span>
              </Link>
            </li>
          ))}
          {users.length > AGENTS && (
            <li className="text-muted-foreground text-sm">
              {t("more", { count: users.length - AGENTS })}
            </li>
          )}
        </ul>
      )}
      <AddToAgent
        resource={{ kind: "skill", id: skillId }}
        name={skillName}
        has={users.map((agent) => agent.id)}
      />
    </SkillAsideSection>
  );
}

/** The line's latest versions; comparing and restoring them is in History. */
export function SkillLatestVersions({
  versions,
  onAll,
}: {
  versions: SkillVersionSummary[];
  onAll: () => void;
}) {
  const t = useTranslations("skills.page.aside");
  const tTree = useTranslations("skills.page.tree");
  const locale = useLocale();
  if (versions.length === 0) return null;
  return (
    <SkillAsideSection
      title={t("versions")}
      action={
        <Button variant="ghost" size="sm" onClick={onAll}>
          {t("history")}
        </Button>
      }
    >
      <ul className="space-y-2 text-sm">
        {versions.slice(0, VERSIONS).map((version) => (
          <li key={version.id} className="flex items-baseline gap-3">
            <span className="font-medium tabular-nums">
              {tTree("number", { number: version.number })}
            </span>
            <span className="text-muted-foreground min-w-0 flex-1 truncate">
              {version.created_by?.name}
            </span>
            <span className="text-muted-foreground shrink-0 text-xs">
              {formatDate(version.created_at, locale)}
            </span>
          </li>
        ))}
      </ul>
    </SkillAsideSection>
  );
}
