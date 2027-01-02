"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Wallet } from "lucide-react";

import { AgentFace } from "@/components/dashboard/agent-face";
import { formatShare } from "@/components/dashboard/format";
import { SplitList } from "@/components/dashboard/primitives/split-list";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { useAgents, useOrganizationList, useSpend } from "@/hooks";
import { seedPastel } from "@/lib/avatar-blob";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import type { Agent } from "@/types/agents";
import type { CostSummary } from "@/types/runs";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";
import { ResultGate } from "./result-gate";

const SHOWN = 3;
const NEAR = 0.8;
const HALF = 0.5;

/** This calendar month in UTC, which is how the server counts a month of spend. */
function thisMonth() {
  const now = new Date();
  const start = (ahead: number) =>
    new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + ahead, 1)).toISOString();
  return { from: start(0), to: start(1) };
}

/** What the organization has spent this month, and on which agents. */
export function SpendResult() {
  const t = useTranslations("chat.resultCards");
  const { spend, isLoading, error, refetch } = useSpend(thisMonth());
  return (
    <ResultGate
      data={spend ?? undefined}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={t("spend.title")}
    >
      {(loaded) => <SpendCard spend={loaded} />}
    </ResultGate>
  );
}

function SpendCard({ spend }: { spend: CostSummary }) {
  const t = useTranslations("chat.resultCards");
  const locale = useLocale();
  const money = useMoney();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { data: organizations } = useOrganizationList();
  const { agents } = useAgents();
  const limit = organizations?.find(({ id }) => id === activeOrgId)?.monthly_budget_usd ?? null;
  const total = Number(spend.month_to_date_usd);
  const share = limit !== null && Number(limit) > 0 ? total / Number(limit) : null;
  // The window's cost, not each agent's own month: that one counts delegated runs a
  // second time, and the rows here have to add up to the total above them.
  const rows = spend.by_agent
    .map((row) => ({ ...row, month: Number(row.cost_usd) }))
    .filter((row) => row.month > 0)
    .sort((a, b) => b.month - a.month);
  const shown = rows.slice(0, SHOWN);
  const rest = total - shown.reduce((sum, row) => sum + row.month, 0);
  const amount = money.cost(total, locale);
  // Whose own limit is worth a look: past half of it, the fullest first.
  const filling = agents
    .flatMap((agent) => {
      const cap = agent.budget_monthly_usd;
      const spent = rows.find((row) => row.agent_id === agent.id)?.month ?? 0;
      return cap && spent / cap >= HALF ? [{ agent, share: spent / cap }] : [];
    })
    .sort((a, b) => b.share - a.share)
    .slice(0, SHOWN);
  return (
    <ResultCard label={t("spend.title")}>
      <ResultHeader
        mark={<ResultMark icon={Wallet} />}
        title={
          limit === null
            ? amount
            : t("spend.of", { spent: amount, limit: money.cost(limit, locale) })
        }
        subtitle={t("spend.title")}
        action={
          share !== null &&
          share >= NEAR && (
            <Badge variant={share >= 1 ? "destructive" : "warning"}>
              {t(share >= 1 ? "spend.over" : "spend.near")}
            </Badge>
          )
        }
      />
      {share !== null && (
        <div className="px-4 pb-4">
          <div className="bg-muted h-2 overflow-hidden rounded-full" aria-hidden>
            <div
              className={cn(
                "h-full rounded-full",
                share >= 1 ? "bg-destructive" : share >= NEAR ? "bg-warning" : "bg-foreground",
              )}
              style={{ width: `${Math.min(share, 1) * 100}%` }}
            />
          </div>
        </div>
      )}
      {shown.length > 0 && (
        <SplitList
          className="border-t px-4 py-3"
          parts={[
            ...shown.map((row) => ({
              id: row.agent_id,
              label: row.agent_name ?? row.agent_slug,
              value: row.month,
              color: seedPastel(row.agent_slug),
              icon: <AgentFace agentId={row.agent_id} className="size-7" />,
              display: money.cost(row.month, locale),
            })),
            // Under half a cent is rounding between the ledger and its rows, not a cost.
            ...(rest >= 0.005
              ? [
                  {
                    id: "rest",
                    label: t("spend.rest"),
                    value: rest,
                    color: "var(--color-muted)",
                    display: money.cost(rest, locale),
                  },
                ]
              : []),
          ]}
        />
      )}
      {filling.length > 0 && (
        <ul className="grid grid-cols-3 gap-2 border-t p-4">
          {filling.map(({ agent, share: used }) => (
            <LimitVessel key={agent.id} agent={agent} share={used} />
          ))}
        </ul>
      )}
      <ResultFooter>
        <Button asChild size="sm" variant="secondary">
          <Link href="/runs?tab=spend">{t("spend.open")}</Link>
        </Button>
      </ResultFooter>
    </ResultCard>
  );
}

/** An agent's monthly limit as a vessel: how full it is, in colour only when it gets tight. */
function LimitVessel({ agent, share }: { agent: Agent; share: number }) {
  const t = useTranslations("chat.resultCards");
  const locale = useLocale();
  return (
    <li className="relative isolate flex min-w-0 flex-col items-center gap-1 overflow-hidden rounded-xl border px-2 py-4 text-center">
      <span
        aria-hidden
        data-vessel
        className={cn(
          "absolute inset-x-0 bottom-0 -z-10 origin-bottom",
          share >= 1 ? "bg-destructive/20" : share >= NEAR ? "bg-warning/20" : "bg-muted",
        )}
        style={{ height: `${Math.min(share, 1) * 100}%` }}
      />
      <AgentFace agentId={agent.id} className="size-9" />
      <span className="text-lg font-semibold tabular-nums">{formatShare(share, locale)}</span>
      <span className="max-w-full truncate text-xs" title={agent.name}>
        {agent.name}
      </span>
      <span className="sr-only">{t("spend.ofLimit")}</span>
    </li>
  );
}
