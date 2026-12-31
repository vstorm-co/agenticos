"use client";

import { useLocale, useTranslations } from "next-intl";

import { ProviderIcon } from "@/components/vault/provider-icon";
import { useProviderCatalog } from "@/hooks";
import { resolveStyle } from "@/lib/dashboard/registry";
import { cardRunsHref } from "@/lib/runs/filter-params";
import type { ModelCount } from "@/types/stats";
import { Breakdown } from "../primitives/breakdown";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/** Which models did the work, as recorded on each run (`model_label`). */
export function ModelMixWidget({ title, hint, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.model-mix");
  const locale = useLocale();
  const style = resolveStyle("model-mix", options?.style);
  const { data: catalog } = useProviderCatalog();
  const providerNames = new Map((catalog?.items ?? []).map((entry) => [entry.id, entry.name]));

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={cardRunsHref({ period, card: options })}
      options={options}
    >
      <UsageBody period={period} emptyKey="model-mix" loadingVariant="bars" options={options}>
        {(usage) => {
          const models = usage.by_model ?? [];
          // A model reached through two providers is two rows of one name.
          const sharesItsName = (row: ModelCount) =>
            models.some((other) => other !== row && other.model_label === row.model_label);
          const nameOf = (row: ModelCount) => {
            const name = row.model_label ?? t("notRecorded");
            if (row.provider === null || !sharesItsName(row)) return name;
            return `${name} · ${providerNames.get(row.provider) ?? row.provider}`;
          };
          const rows = models.map((row) => ({
            // How often this model sent broken JSON that had to be repaired - a
            // signal for picking models, said only where it happened. In the
            // label, which the bars and the donut's legend both show, rather
            // than in the bars' narrow value column.
            label: row.tool_args_repaired
              ? t("modelRepaired", {
                  model: nameOf(row),
                  repaired: row.tool_args_repaired.toLocaleString(locale),
                })
              : nameOf(row),
            value: row.runs,
            // The provider's mark beside the model, as Spend draws it, so
            // `claude-sonnet-4-5` and `google/gemini-2.5-flash` read at a glance.
            icon: row.provider ? (
              <ProviderIcon provider={row.provider} className="size-4" />
            ) : undefined,
            // The list is narrowed by a model's name alone, so a row that shares its
            // name or recorded none cannot open its own runs.
            href:
              row.model_label && !sharesItsName(row)
                ? cardRunsHref({ period, card: options, filters: { model: row.model_label } })
                : undefined,
          }));
          const total = rows.reduce((sum, row) => sum + row.value, 0);
          return (
            <Breakdown
              rows={rows}
              style={style === "donut" ? "donut" : "bars"}
              centerLabel={total.toLocaleString(locale)}
              centerSub={t("unit")}
            />
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
