"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Badge, Button } from "@/components/ui";
import { useAgents } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { isRunnable } from "@/lib/explore";
import { namedAt, namedIn, type Listing } from "@/lib/listed-results";
import { ResultCard, ResultFooter, ResultRow, ResultRows } from "./result-card";

/** More than this is the Agents page. */
const SHOWN = 6;

/** The agents an answer names, as they are now, each with the way to use it. */
export function ListedAgents({ listing, answer }: { listing: Listing; answer: string }) {
  const t = useTranslations("chat.resultCards");
  const { agents } = useAgents();
  const named = agents
    .filter((agent) => listing.names.has(agent.id) && namedIn(answer, agent.name))
    .sort((a, b) => namedAt(answer, a.name) - namedAt(answer, b.name));
  if (named.length === 0) return null;
  const shown = named.slice(0, SHOWN);
  return (
    <ResultCard label={t("agents.title")}>
      <ResultRows flush>
        {shown.map((agent) => {
          const live = agent.status === "published";
          const ask = isRunnable(agent);
          return (
            <ResultRow key={agent.id}>
              <AgentAvatar
                agentId={agent.id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="md"
              />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{agent.name}</span>
                {agent.description && (
                  <span className="text-muted-foreground block truncate text-[13px]">
                    {agent.description}
                  </span>
                )}
              </span>
              <Badge variant={live ? "success" : "warning"} className="shrink-0 max-sm:hidden">
                {live ? t("published") : t("draft")}
              </Badge>
              {(ask || agent.can_edit) && (
                <Button asChild size="sm" variant={ask ? "secondary" : "ghost"}>
                  <Link
                    href={ask ? `${ROUTES.CHAT}?with=${agent.id}` : ROUTES.AGENT_DETAIL(agent.id)}
                    aria-label={t(ask ? "agents.askNamed" : "agents.openNamed", {
                      name: agent.name,
                    })}
                  >
                    {ask ? t("agents.ask") : t("open")}
                  </Link>
                </Button>
              )}
            </ResultRow>
          );
        })}
      </ResultRows>
      {listing.total > shown.length && (
        <ResultFooter>
          <span className="text-muted-foreground text-[13px]">
            {t("agents.of", { shown: shown.length, total: listing.total })}
          </span>
          <Button asChild size="sm" variant="ghost" className="ml-auto">
            <Link href={ROUTES.AGENTS}>{t("agents.all")}</Link>
          </Button>
        </ResultFooter>
      )}
    </ResultCard>
  );
}
