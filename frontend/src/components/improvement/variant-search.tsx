"use client";

import { useMoney } from "@/components/providers/currency-provider";
import { useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, Card } from "@/components/ui";
import { useImprovement } from "@/hooks/use-improvements";
import { getErrorMessage } from "@/lib/api-error";
import { subjectOf } from "@/lib/improvement-subject";
import { currentAttempt } from "@/lib/improvement-steps";
import type { Improvement, VariantSearch as Search } from "@/types/improvement";

/**
 * A search attempt's progress and the best variants it found. A score is the share of
 * required checks passed on training questions only; the verdict comes from the check
 * after Changes. At Changes, before the check, a person may bring another of the best
 * variants instead of the one the search chose.
 */
export function VariantSearch({
  session,
  choosable,
}: {
  session: Improvement;
  choosable: boolean;
}) {
  const actions = useImprovement(subjectOf(session), session.id);
  const search = currentAttempt(session)?.variant_search;
  if (!search) return null;
  return (
    <VariantSearchCard
      search={search}
      choosable={choosable}
      choose={(id) => actions.chooseVariant.mutateAsync(id)}
      choosing={actions.chooseVariant.isPending}
    />
  );
}

/**
 * The search card itself. `kind` names what was searched, which the scores and the
 * caveat speak of; `children` says more under the title, as which agent answered.
 */
export function VariantSearchCard({
  search,
  choosable,
  choose,
  choosing,
  kind = "instructions",
  children,
}: {
  search: Search;
  choosable: boolean;
  choose: (variantId: string) => Promise<unknown>;
  choosing: boolean;
  kind?: "instructions" | "skill";
  children?: ReactNode;
}) {
  const t = useTranslations("improvement.search");
  const tSkill = useTranslations("skillImprovement.search");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const money = useMoney();
  const [error, setError] = useState<string | null>(null);
  const percent = (score: number | null) =>
    score === null ? "—" : new Intl.NumberFormat(locale, { style: "percent" }).format(score);
  const scores = { seed: percent(search.seed_score), best: percent(search.best_score) };
  return (
    <Card className="space-y-3 p-4 text-sm" data-tour="improvement-search">
      <h3 className="font-medium">{t("title")}</h3>
      {children}
      <p>
        {t("progress", {
          tried: search.tried,
          max: search.max_variants,
          questions: search.questions,
        })}
      </p>
      <p>
        {t("spent", {
          cost: money.cost(search.cost_usd, locale),
          budget: money.cost(search.budget_usd, locale),
        })}
      </p>
      <p>{kind === "skill" ? tSkill("scores", scores) : t("scores", scores)}</p>
      {search.stop_reason && <p>{t(`ended.${search.stop_reason}`)}</p>}
      <p className="text-muted-foreground text-xs">
        {kind === "skill" ? tSkill("notVerdict") : t("notVerdict")}
      </p>
      <p className="text-muted-foreground text-xs">{t("overshoot")}</p>
      {search.top.length > 0 && (
        <ol className="space-y-2">
          {search.top.map((variant, index) => (
            <li key={variant.id} className="space-y-1 rounded-lg border p-3">
              <p className="font-medium">
                {t("variant", { number: index + 1, score: percent(variant.train_score) })}
              </p>
              {variant.rationale && (
                <p className="text-muted-foreground text-xs">{variant.rationale}</p>
              )}
              {variant.id === search.chosen_variant_id ? (
                <p className="text-xs font-medium">{t("chosen")}</p>
              ) : (
                choosable && (
                  <Button
                    size="sm"
                    variant="outline"
                    loading={choosing}
                    onClick={() => {
                      setError(null);
                      choose(variant.id).catch((failure: unknown) =>
                        setError(getErrorMessage(failure, tErrors)),
                      );
                    }}
                  >
                    {t("choose")}
                  </Button>
                )
              )}
            </li>
          ))}
        </ol>
      )}
      {error && (
        <p role="alert" className="text-destructive-ink text-sm">
          {error}
        </p>
      )}
    </Card>
  );
}
