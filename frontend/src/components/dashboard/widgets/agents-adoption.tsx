"use client";

import { useState } from "react";
import { Archive } from "lucide-react";
import { useTranslations } from "next-intl";

import { useAgents } from "@/hooks";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ArchiveAgentDialog } from "@/components/agents/archive-agent-dialog";
import type { Agent } from "@/types/agents";
import { runsHref } from "@/lib/runs/filter-params";
import { BarList } from "../primitives/bar-list";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * Which agents carry the traffic - and which published ones nobody ran.
 * The idle list is the half that prompts action: an adopted agent needs
 * nothing, a forgotten one needs either users or archiving.
 */
export function AgentsAdoptionWidget({
  title,
  hint,
  period,
  seeAll,
  options,
}: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.agents");
  const { agents } = useAgents();
  const [archiving, setArchiving] = useState<Agent | null>(null);

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      <UsageBody period={period} emptyKey="agents" loadingVariant="bars" options={options}>
        {(usage) => {
          const byAgent = usage.by_agent ?? [];
          const ran = new Set(byAgent.map((row) => row.agent_id));
          const idle = agents.filter((agent) => agent.status === "published" && !ran.has(agent.id));
          // Whether an agent has a picture is not in the usage response - the
          // catalog this card already loads for its idle half knows, so the
          // join is free and the card asks for nothing more.
          const hasAvatar = new Map(agents.map((agent) => [agent.id, agent.has_avatar ?? false]));
          // The handle, because that is what the face is drawn from - the usage
          // rows name an agent by id and this is where the id becomes a picture.
          const handles = new Map(agents.map((agent) => [agent.id, agent.slug]));
          return (
            <div className="flex h-full flex-col justify-between gap-3">
              <BarList
                items={byAgent.slice(0, 5).map((row) => ({
                  label: row.name,
                  value: row.runs,
                  href: runsHref({ period, agentId: row.agent_id }),
                  icon: (
                    <AgentAvatar
                      agentId={row.agent_id}
                      slug={handles.get(row.agent_id) ?? ""}
                      hasAvatar={hasAvatar.get(row.agent_id) ?? false}
                      size="sm"
                      className="h-5 w-5"
                    />
                  ),
                }))}
              />
              {idle.length > 0 ? (
                <p className="text-muted-foreground text-xs">
                  {t("idle")}{" "}
                  {idle.map((agent) => (
                    <span
                      key={agent.id}
                      className="border-warning/35 bg-warning/10 text-foreground mr-1 inline-flex items-center gap-1 rounded-full border px-2 py-0.5 whitespace-nowrap"
                    >
                      {agent.name}
                      {agent.can_edit && (
                        <button
                          type="button"
                          aria-label={t("archiveIdle", { name: agent.name })}
                          title={t("archiveIdle", { name: agent.name })}
                          className="text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded-full focus-visible:ring-2"
                          onClick={() => setArchiving(agent)}
                        >
                          <Archive aria-hidden className="h-3 w-3" />
                        </button>
                      )}
                    </span>
                  ))}
                </p>
              ) : null}
            </div>
          );
        }}
      </UsageBody>
      {archiving && <ArchiveAgentDialog agent={archiving} onClose={() => setArchiving(null)} />}
    </WidgetFrame>
  );
}
