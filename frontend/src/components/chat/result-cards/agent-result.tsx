"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { useAgent, useCapabilityCatalog } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { AgentDetail, McpServerRef } from "@/types/agents";
import { ResultCard, ResultFacts, ResultFooter, ResultHeader } from "./result-card";
import { ResultGate } from "./result-gate";

/** An agent the turn made or changed, as it stands now: what it can do, knows and may spend. */
export function AgentResult({ id, title }: { id: string; title: string | null }) {
  const { agent, isLoading, error, refetch } = useAgent(id);
  return (
    <ResultGate
      data={agent}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.AGENT_DETAIL(id)}
    >
      {(loaded) => <AgentCard agent={loaded} />}
    </ResultGate>
  );
}

/** A binding holds ids, not names: only a personal one says which service it is. */
function serverName(server: McpServerRef): string {
  if (server.account === "personal") return server.catalog_key;
  return server.account === "platform" ? "AgenticOS" : "MCP";
}

function AgentCard({ agent }: { agent: AgentDetail }) {
  const t = useTranslations("chat.resultCards");
  const locale = useLocale();
  const money = useMoney();
  const { capabilities } = useCapabilityCatalog();
  // A reader without the configuration is served an agent with no draft to describe.
  const spec = agent.can_view_configuration === false ? null : agent.draft_spec;
  const named = (spec?.capabilities ?? []).flatMap((binding) => {
    const entry = capabilities.find((candidate) => candidate.id === binding.id);
    return entry ? [entry.name] : [];
  });
  const tools = [...named, ...(spec?.mcp_servers ?? []).map(serverName)];
  const budget = spec?.budget?.monthly_usd;
  const href = ROUTES.AGENT_DETAIL(agent.id);
  const live = agent.status === "published";

  return (
    <ResultCard label={agent.name}>
      <ResultHeader
        mark={
          <AgentAvatar
            agentId={agent.id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar}
            colorSlot={agent.avatar_color}
            size="md"
          />
        }
        title={agent.name}
        subtitle={agent.description}
        action={
          <Badge variant={live ? "success" : "secondary"}>
            {live ? t("published") : t("draft")}
          </Badge>
        }
      />
      {spec && (
        <ResultFacts
          facts={[
            {
              label: t("agent.tools"),
              value:
                tools.length === 0 ? (
                  t("agent.noTools")
                ) : (
                  <span title={tools.join(", ")}>
                    {t("agent.firstAndMore", { first: tools[0] ?? "", more: tools.length - 1 })}
                  </span>
                ),
            },
            {
              label: t("agent.knowledge"),
              value: t("agent.bases", { count: spec.collection_ids.length }),
            },
            {
              label: t("agent.budget"),
              value:
                budget == null
                  ? t("agent.noLimit")
                  : t("agent.perMonth", { amount: money.cost(budget, locale) }),
            },
          ]}
        />
      )}
      <ResultFooter>
        {agent.can_edit && (
          <Button asChild size="sm">
            <Link href={`${href}?test=open`}>{t("tryIt")}</Link>
          </Button>
        )}
        <Button asChild size="sm" variant="secondary">
          <Link href={href}>{t("agent.open")}</Link>
        </Button>
        {agent.can_publish && !live && (
          <Button asChild size="sm" variant="ghost" className="ml-auto">
            <Link href={`${href}?publish=1`}>{t("publish")}</Link>
          </Button>
        )}
      </ResultFooter>
    </ResultCard>
  );
}
