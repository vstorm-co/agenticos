"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { AnimatedAmount, DeltaChip, Figure } from "@/components/ui";

import { useProviderCatalog, useSpend } from "@/hooks";
import { SpendPartsHelp } from "@/components/runs/spend-parts-help";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { cardRunsHref } from "@/lib/runs/filter-params";
import type { UsageStats } from "@/types/stats";
import { deltaPercent } from "../format";
import { BarList } from "../primitives/bar-list";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { ranNothing, UsageBody } from "./usage-body";

/** Evals, indexing and platform work cost money without being counted as runs. */
function costNothing(usage: UsageStats): boolean {
  return ranNothing(usage) && !(Number(usage.cost?.period_usd) > 0);
}

/**
 * Two truths about money, deliberately both. The headline, the split and the
 * providers are the period's, from the composed stats response, and move with
 * the filter. The fine-print line is the calendar month-to-date from GET
 * /spend - it reconciles against an invoice and must not move with a dashboard
 * filter. That figure exists only for the whole organization, so a card narrowed
 * to a group, an agent or a person leaves the line out. The delta's tone is
 * inverted: rising spend is the red direction.
 *
 * The headline is the **whole** bill: every run plus what the worker spent
 * indexing documents. It was model spend alone while the month-to-date line
 * under it was both, so a deployment doing any ingestion had two different
 * definitions of cost on one card and nothing saying which was which. The split
 * is here rather than on a card of its own because a reader asking where the
 * money went is already looking at this one; two money cards is one answer in
 * two places.
 */
export function SpendWidget({ title, hint, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.spend");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { data: catalog } = useProviderCatalog();
  const providerNames = new Map((catalog?.items ?? []).map((entry) => [entry.id, entry.name]));
  const narrowed = Boolean(options?.groupId || options?.agentId || options?.userId);
  const { spend } = useSpend(30, { enabled: !narrowed });

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={cardRunsHref({ period, card: options, tab: "spend" })}
      options={options}
    >
      <UsageBody period={period} emptyKey="spend" isEmpty={costNothing} options={options}>
        {(usage) => {
          const cost = usage.cost;
          const current = Number(cost?.period_usd ?? 0);
          const previous = Number(cost?.previous_period_usd ?? 0);
          const delta = deltaPercent(current, previous);
          const part = (usd: string | undefined) =>
            Number(usd) > 0 ? formatMoney(usd, locale) : "none";
          const parts = {
            evals: part(cost?.eval_usd),
            improving: part(cost?.authoring_usd),
            platform: part(cost?.background_usd),
            ingestion: part(cost?.ingestion_usd),
          };
          return (
            <div className="flex h-full flex-col justify-between gap-3">
              <Figure
                // The one figure on this card somebody watches change: the
                // filter moves and the bill moves with it. The bars and the
                // month-to-date line below stay formatted text - they are read
                // once, not watched.
                value={
                  <AnimatedAmount
                    value={cost?.period_usd}
                    label={t("spentLabel", { amount: formatMoney(cost?.period_usd, locale) })}
                  />
                }
                unit={t("unit")}
                delta={
                  delta !== null ? (
                    <DeltaChip delta={delta} label={t("delta")} rising="bad" />
                  ) : undefined
                }
                // The parts of the bill, and only the ones something was spent on:
                // a deployment with no knowledge base should not read a line about
                // a subsystem it does not use. The bars below split the same money by
                // who was paid, all of it but the indexing, so the two stay apart -
                // two splits in one list read as one.
                caption={
                  Object.values(parts).some((amount) => amount !== "none") ? (
                    <>
                      {t("split", { agents: formatMoney(cost?.model_usd, locale), ...parts })}{" "}
                      <SpendPartsHelp period={period} groupId={options?.groupId} />
                    </>
                  ) : undefined
                }
              />
              <BarList
                items={(cost?.by_provider ?? []).map((row) => ({
                  // The provider's name and mark, as the vault shows it -
                  // `openrouter` is an id, not something a reader looks for.
                  label:
                    row.provider === null
                      ? t("notRecorded")
                      : (providerNames.get(row.provider) ?? row.provider),
                  value: Number(row.cost_usd),
                  display: formatMoney(row.cost_usd, locale),
                  icon:
                    row.provider === null ? undefined : (
                      <ProviderIcon provider={row.provider} className="size-4" />
                    ),
                }))}
              />
              {spend && !narrowed ? (
                <p className="text-muted-foreground border-foreground/8 border-t pt-3 text-xs">
                  {t("monthToDate", { amount: formatMoney(spend.month_to_date_usd, locale) })}
                </p>
              ) : null}
            </div>
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
