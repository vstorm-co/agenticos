"use client";

import Link from "next/link";
import { useState } from "react";
import { Broom } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { ArchiveAgentDialog } from "@/components/agents/archive-agent-dialog";
import { FindingActions, FindingBadge, HousekeepingHint } from "@/components/housekeeping";
import { useMoney } from "@/components/providers/currency-provider";
import { useHousekeepingFindings, useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import { ROUTES } from "@/lib/constants";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { WidgetFrame } from "../widget-frame";
import { WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const TYPES: readonly HousekeepingResourceType[] = [
  "agent",
  "workflow",
  "routine",
  "watch",
  "knowledge_base",
  "skill",
  "skill_fork",
  "mcp_connection",
  "channel_bot",
  "api_key",
  "secret",
  "eval_suite",
  "model_profile",
];

/**
 * Agent suggestions the card opens rather than archives: already archived, about its
 * model, or a draft never published, which its owner deletes on the agents tab.
 */
const UNARCHIVED_BY_WIDGET = new Set(["archived_long", "expensive_model", "never_published"]);

/** How many suggestions the card lists; the rest wait on their tabs. */
const SHOWN = 3;

/** The tab whose To review filter lists a type, for the types that have one. */
const TYPE_HREF: Record<HousekeepingResourceType, string> = {
  agent: `${ROUTES.AGENTS}?show=review`,
  workflow: `${ROUTES.WORKFLOWS}?show=review`,
  routine: `${ROUTES.ROUTINES}?show=review`,
  watch: `${ROUTES.ROUTINES}?show=review`,
  knowledge_base: `${ROUTES.RAG}?show=review`,
  skill: `${ROUTES.SKILLS}?show=review`,
  skill_fork: `${ROUTES.SKILLS}?show=review`,
  mcp_connection: `${ROUTES.MCP_SERVERS}?show=review`,
  channel_bot: `${ROUTES.CHANNELS}?show=review`,
  api_key: `${ROUTES.SETTINGS_API_KEYS}?show=review`,
  secret: `${ROUTES.VAULT}?show=review`,
  eval_suite: `${ROUTES.EVALS}?show=review`,
  model_profile: `${ROUTES.AGENTS}?show=review`,
};

function resourceHref(finding: HousekeepingFinding): string {
  switch (finding.resource_type) {
    case "agent":
      return finding.rule === "agent_expensive_model"
        ? `${ROUTES.AGENT_DETAIL(finding.resource_id)}?focus=model`
        : ROUTES.AGENT_DETAIL(finding.resource_id);
    case "workflow":
      return ROUTES.WORKFLOW_DETAIL(finding.resource_id);
    case "routine":
      return `${ROUTES.ROUTINES}?routine=${finding.resource_id}`;
    case "watch":
      return `${ROUTES.ROUTINES}?watch=${finding.resource_id}`;
    case "knowledge_base":
      return ROUTES.RAG_DETAIL(finding.resource_id);
    case "skill":
      return `${ROUTES.SKILLS}?skill=${finding.resource_id}`;
    case "skill_fork":
      return `${ROUTES.SKILLS}?skill=${String(finding.params.skill_id)}`;
    case "mcp_connection":
      return typeof finding.params.server_key === "string"
        ? `${ROUTES.MCP_SERVERS}?server=${encodeURIComponent(finding.params.server_key)}`
        : `${ROUTES.MCP_SERVERS}?show=review`;
    case "channel_bot":
      return `${ROUTES.CHANNELS}?show=review`;
    case "api_key":
      return `${ROUTES.SETTINGS_API_KEYS}?show=review`;
    case "secret":
      return `${ROUTES.VAULT}?show=review`;
    case "eval_suite":
      return typeof finding.params.agent_id === "string"
        ? `${ROUTES.AGENT_DETAIL(finding.params.agent_id)}?tab=evals`
        : `${ROUTES.EVALS}?show=review`;
    case "model_profile":
      return `${ROUTES.AGENTS}?show=review`;
  }
}

function saving(finding: HousekeepingFinding): number {
  return finding.estimated_monthly_usd === null ? 0 : Number(finding.estimated_monthly_usd);
}

/**
 * One suggestion per resource - a resource's suggestions are alternatives - the
 * largest saving first, and the oldest first where amounts are hidden or equal.
 */
function topFindings(findings: HousekeepingFinding[], count: number): HousekeepingFinding[] {
  const best = new Map<string, HousekeepingFinding>();
  for (const finding of findings) {
    const key = `${finding.resource_type}:${finding.resource_id}`;
    const held = best.get(key);
    if (held === undefined || saving(finding) > saving(held)) best.set(key, finding);
  }
  return [...best.values()]
    .sort((a, b) => saving(b) - saving(a) || a.first_seen_at.localeCompare(b.first_seen_at))
    .slice(0, count);
}

/**
 * What the caller could clean up: how many resources wait for review and what
 * that would save, by type, and the three worth acting on first. It takes no
 * space on the page when there is nothing to review.
 */
export function HousekeepingWidget({ title, hint, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const tHousekeeping = useTranslations("housekeeping");
  const locale = useLocale();
  const money = useMoney();
  const summary = useHousekeepingSummary();
  const suggestions = useHousekeepingFindings(TYPES);
  const [archiving, setArchiving] = useState<HousekeepingFinding | null>(null);

  const items = summary.data?.items ?? [];
  const count = items.reduce((total, item) => total + item.count, 0);
  const empty = summary.isLoading || (!summary.error && summary.data !== undefined && count === 0);
  const amounts = items.flatMap((item) =>
    item.estimated_monthly_usd === null ? [] : [Number(item.estimated_monthly_usd)],
  );
  const amount =
    summary.data?.money_visible && amounts.length > 0
      ? money.format(String(amounts.reduce((total, value) => total + value, 0)), locale)
      : null;
  const top = topFindings(suggestions.findings, SHOWN);

  const actionsFor = (finding: HousekeepingFinding) =>
    finding.resource_type === "agent" && !UNARCHIVED_BY_WIDGET.has(finding.reason_key)
      ? [
          {
            key: "archive",
            label: tHousekeeping("actions.archive"),
            onSelect: () => setArchiving(finding),
          },
        ]
      : [{ key: "open", label: t("open"), href: resourceHref(finding) }];

  return (
    <div className="h-full" data-widget-empty={empty || undefined}>
      <WidgetFrame title={title} hint={hint} options={options}>
        {summary.isLoading ? (
          <WidgetSkeleton />
        ) : summary.error ? (
          <WidgetErrorBody onRetry={() => void summary.refetch()} />
        ) : count === 0 ? (
          <p className="text-muted-foreground flex items-center gap-2 py-4 text-sm">
            <Broom aria-hidden className="h-4 w-4" />
            {t("empty")}
          </p>
        ) : (
          <div className="flex flex-col gap-3 text-sm">
            <p className="font-medium">
              {t("toReview", { count })}
              {amount !== null && <> · {t("amount", { amount })}</>}
            </p>
            <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
              {items.map((item) => {
                const label = t(`types.${item.resource_type}`, { count: item.count });
                return (
                  <li key={item.resource_type}>
                    <Link
                      href={TYPE_HREF[item.resource_type]}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
            <HousekeepingHint />
            {suggestions.error ? (
              <WidgetErrorBody onRetry={suggestions.refetch} />
            ) : (
              <ul className="divide-border divide-y">
                {top.map((finding) => (
                  <li
                    key={finding.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2"
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <Link href={resourceHref(finding)} className="truncate font-medium">
                        {finding.resource_name || t("unnamed")}
                      </Link>
                      <FindingBadge finding={finding} />
                    </span>
                    <FindingActions finding={finding} actions={actionsFor(finding)} />
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </WidgetFrame>
      {archiving && (
        <ArchiveAgentDialog
          agent={{ id: archiving.resource_id, name: archiving.resource_name }}
          onClose={() => setArchiving(null)}
        />
      )}
    </div>
  );
}
