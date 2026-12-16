"use client";

import { CircleHelp } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";

import { ReviewScope } from "./housekeeping-notice";

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** Where the cheaper model comes from, as the copy selects on. */
function modelSource(params: HousekeepingFinding["params"]): string {
  if (typeof params.cheaper_model === "string") return "add";
  if (params.same_provider === true) return "own";
  if (params.same_provider === false) return "elsewhere";
  return "unknown";
}

/**
 * The costly-model suggestion in two lines, what it spends and what switching could
 * save, with the run count, both totals and what else the agent spent behind "?".
 * The saving is the difference of the two totals as printed; a reader who may not
 * see spending gets the model names alone.
 */
export function ExpensiveModelFigures({
  finding,
}: {
  finding: Pick<HousekeepingFinding, "params" | "estimated_monthly_usd">;
}) {
  const t = useTranslations("housekeeping.expensiveModel");
  const money = useMoney();
  const locale = useLocale();
  const { params } = finding;
  const amount = (value: unknown) =>
    typeof value === "string" ? money.format(value, locale) : null;
  const spent = amount(params.spent_usd);
  const cheaperSpent = amount(params.cheaper_spent_usd);
  const recorded = amount(params.recorded_usd);
  const saving = amount(finding.estimated_monthly_usd);
  const profile = text(params.profile);
  const cheaper = text(params.cheaper_profile);
  const rest = text(params.rest);
  return (
    <span className="flex items-start gap-2">
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span>
          {spent === null ? t("model", { profile }) : t("spending", { amount: spent, profile })}
        </span>
        <span>
          {saving === null
            ? t("cheaperOption", { model: cheaper })
            : t("couldSave", { amount: saving, model: cheaper })}
        </span>
      </span>
      <ReviewScope>
        <Popover>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="text-muted-foreground -mt-0.5 size-6 shrink-0"
              aria-label={t("about")}
            >
              <CircleHelp aria-hidden className="size-4" />
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" className="space-y-1.5 text-xs">
            <p>
              {t("runs", {
                runs: typeof params.runs === "number" ? params.runs : 0,
                days: typeof params.days === "number" ? params.days : 30,
                profile,
                spent: spent ?? "none",
              })}
            </p>
            <p>
              {t("cheaper", {
                model: cheaper,
                source: modelSource(params),
                cost: cheaperSpent ?? "none",
              })}
            </p>
            {recorded !== null && rest !== "" && <p>{t("rest", { recorded, rest })}</p>}
            <p className="text-muted-foreground">{t("nothingChanges")}</p>
          </PopoverContent>
        </Popover>
      </ReviewScope>
    </span>
  );
}
