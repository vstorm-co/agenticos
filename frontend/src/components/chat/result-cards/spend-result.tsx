"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Wallet } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { useAgents, useOrganizationList, useSpend } from "@/hooks";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import type { CostSummary } from "@/types/runs";
import {
  ResultCard,
  ResultFooter,
  ResultHeader,
  ResultMark,
  ResultRow,
  ResultRows,
} from "./result-card";
import { ResultGate } from "./result-gate";

const SHOWN = 3;
const NEAR = 0.8;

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
        <ResultRows>
          {shown.map((row) => {
            const agent = agents.find(({ id }) => id === row.agent_id);
            return (
              <ResultRow key={row.agent_id}>
                <AgentAvatar
                  agentId={row.agent_id}
                  slug={row.agent_slug}
                  hasAvatar={agent?.has_avatar}
                  colorSlot={agent?.avatar_color}
                  size="sm"
                />
                <span className="min-w-0 flex-1 truncate">{row.agent_name ?? row.agent_slug}</span>
                <span className="font-medium tabular-nums">{money.cost(row.month, locale)}</span>
              </ResultRow>
            );
          })}
          {/* Under half a cent is rounding between the ledger and its rows, not a cost. */}
          {rest >= 0.005 && (
            <ResultRow>
              <span className="text-muted-foreground min-w-0 flex-1">{t("spend.rest")}</span>
              <span className="tabular-nums">{money.cost(rest, locale)}</span>
            </ResultRow>
          )}
        </ResultRows>
      )}
      <ResultFooter>
        <Button asChild size="sm" variant="secondary">
          <Link href="/runs?tab=spend">{t("spend.open")}</Link>
        </Button>
      </ResultFooter>
    </ResultCard>
  );
}
