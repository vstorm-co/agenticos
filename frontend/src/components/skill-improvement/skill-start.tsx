"use client";

import { MonetaryInput } from "@/components/money/monetary-input";
import { useMonetaryInputs } from "@/hooks/use-monetary-inputs";
import { useMoney } from "@/components/providers/currency-provider";

import { Sparkles, MessageSquare } from "lucide-react";
import { SectionCard } from "@/components/settings/settings-section";
import { EmptyState } from "@/components/states";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useLocale, useTranslations } from "next-intl";

import { limitValue, sessionLimit } from "@/components/evals/format";
import { EvidenceOnly, evidenceOnlyDataset } from "@/components/improvement/evidence-only";
import { StartMode } from "@/components/improvement/start-search";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Label } from "@/components/ui";
import { useSkillImprovements } from "@/hooks/use-skill-improvement";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { openImprovement } from "@/lib/improvement-steps";
import type { ImprovementMode } from "@/types/improvement";
import type { SkillImprovementEstimate, SkillSearchTarget } from "@/types/skill-improvement";
import { SkillSearchAgentPicker } from "./skill-search-agent";

/** How long a search's budget, model or agent must rest before it is priced again. */
const SEARCH_PRICE_DELAY_MS = 400;

/**
 * Starting a session on one line of the skill: which agents it will be checked on,
 * the ones that cannot be, named before anything is spent, and what it costs.
 */
export function SkillStart({
  skillId,
  forkId,
  fromRun = null,
}: {
  skillId: string;
  forkId: string | null;
  /** An agent's session that handed its problems with this skill over. */
  fromRun?: string | null;
}) {
  const monetary = useMonetaryInputs();
  const money = useMoney();
  const t = useTranslations("skillImprovement.start");
  const ts = useTranslations("improvement.startSearch");
  const setup = useTranslations("improvementSetup");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const { sessions, isLoading, error, estimate, start } = useSkillImprovements(skillId, {
    forkId,
    fromRun,
  });
  const [quoted, setQuoted] = useState<{ key: string; value: SkillImprovementEstimate } | null>(
    null,
  );
  // Null until the person types one, so a new quote fills in its own limit until then.
  const [typedLimit, setTypedLimit] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<string | null>(null);
  const [mode, setMode] = useState<ImprovementMode>("steps");
  const [searchBudget, setSearchBudget] = useState("");
  const [gradingModel, setGradingModel] = useState<string | null>(null);
  const [agentId, setAgentId] = useState<string | null>(null);
  const open = openImprovement(sessions);
  const { mutateAsync: price } = estimate;
  const searchLimit = limitValue(searchBudget);
  const search = useMemo<SkillSearchTarget | null>(
    () =>
      mode === "search" && Number(searchLimit) > 0
        ? {
            mode: "search",
            search: { budget_usd: searchLimit, grading_model_profile_id: gradingModel },
            search_agent_id: agentId,
          }
        : null,
    [mode, searchLimit, gradingModel, agentId],
  );
  const priceable = mode === "steps" || search !== null;
  const asked = JSON.stringify(search);
  const quote = quoted?.value ?? null;
  // A quote answers the request it was asked for; one still on its way for an older
  // request is dropped, and Start waits for the answer to the current one.
  const fresh = quoted?.key === asked;

  // Priced only once the line's sessions are read: an open one is continued, not priced.
  useEffect(() => {
    if (isLoading || error || open || !priceable) return;
    let current = true;
    const ask = () =>
      price(JSON.parse(asked) as SkillSearchTarget | null).then(
        (value) => {
          if (!current) return;
          setQuoted({ key: asked, value });
          setRefusal(null);
          setEvidence(null);
        },
        (failure: unknown) => {
          if (!current) return;
          setEvidence(evidenceOnlyDataset(failure));
          setRefusal(getErrorMessage(failure, tErrors));
        },
      );
    const timer = setTimeout(() => void ask(), asked === "null" ? 0 : SEARCH_PRICE_DELAY_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [isLoading, error, open, priceable, asked, price, tErrors]);

  if (isLoading) return <LoadingState variant="pending" />;
  if (error) return <ErrorState description={getErrorMessage(error, tErrors)} />;
  if (open) {
    return (
      <p className="text-sm">
        {t("openSession")}{" "}
        <Link
          className="underline underline-offset-4"
          href={`${ROUTES.SKILL_DETAIL(skillId)}/improve/${open.id}`}
        >
          {t("continue")}
        </Link>
      </p>
    );
  }
  if (evidence !== null && quote === null) return <EvidenceOnly datasetId={evidence} />;
  if (refusal !== null && quote === null) return <ErrorState description={refusal} />;
  if (quote === null) return <LoadingState variant="pending" />;

  const limit = typedLimit ?? sessionLimit(quote);
  const typed = Number(limitValue(limit));
  // The session is refused a limit that cannot pay for its first proposal.
  const belowEstimate = typed > 0 && typed < Number(quote.total_usd);
  const searchAgents = mode === "search" ? (quote.search_agents ?? []) : [];
  const answering = agentId ?? quote.search_agent_id ?? null;
  const searchBlocked =
    mode === "search" &&
    (search === null ||
      !fresh ||
      !searchAgents.some((agent) => agent.agent_id === answering && agent.available));

  async function begin() {
    if (
      !start.isPending &&
      quote?.affordable &&
      quote.reason === null &&
      typed > 0 &&
      !belowEstimate &&
      !searchBlocked
    ) {
      setRefusal(null);
      try {
        const { budget_usd, monetary_inputs } = monetary.payload(
          { budget_usd: limitValue(limit) },
          search === null ? ["budget_usd"] : ["budget_usd", "search.budget_usd"],
        );
        const session = await start.mutateAsync({
          budgetUsd: budget_usd,
          search,
          monetaryInputs: monetary_inputs,
        });
        router.push(`${ROUTES.SKILL_DETAIL(skillId)}/improve/${session.id}`);
      } catch (failure) {
        setRefusal(getErrorMessage(failure, tErrors));
      }
    }
  }
  if (quote.reason === "no_evidence")
    return (
      <SectionCard title={t("title")} icon={Sparkles} tour="skill-improvement-start">
        <EmptyState
          icon={MessageSquare}
          title={setup("noFeedback")}
          description={t("noEvidence")}
          cta={{ label: setup("openChat"), onClick: () => router.push(ROUTES.CHAT) }}
        />
      </SectionCard>
    );
  return (
    <SectionCard title={t("title")} icon={Sparkles} tour="skill-improvement-start">
      <div className="space-y-5">
        <p className="text-sm leading-relaxed">
          {t("reads", { runs: quote.evidence_runs, agents: quote.agents })}
        </p>
        {quote.hidden_agents > 0 && (
          <p className="text-muted-foreground text-xs">
            {t("hidden", { count: quote.hidden_agents })}
          </p>
        )}
        {quote.usage_unknown > 0 && (
          <p className="text-muted-foreground text-xs">
            {t("usageUnknown", { count: quote.usage_unknown })}
          </p>
        )}
        <p className="text-muted-foreground text-xs">{t("checkNamedLater")}</p>
        <StartMode
          monetary={monetary}
          mode={mode}
          onModeChange={(chosen) => {
            if (chosen === "search" && !searchBudget) setSearchBudget(sessionLimit(quote));
            setMode(chosen);
          }}
          searchHint={t("search.hint")}
          budget={searchBudget}
          onBudgetChange={setSearchBudget}
          gradingModelId={gradingModel}
          onGradingModelChange={setGradingModel}
        >
          {search === null ? (
            <p className="text-muted-foreground text-sm">{t("search.needsBudget")}</p>
          ) : fresh ? (
            <SkillSearchAgentPicker agents={searchAgents} value={answering} onChange={setAgentId} />
          ) : (
            <p className="text-muted-foreground text-sm">{t("search.pricing")}</p>
          )}
        </StartMode>
        <div className="bg-muted/30 space-y-4 rounded-xl border p-4">
          <p className="text-sm font-medium">{setup("costs")}</p>
          <p className="text-muted-foreground text-sm leading-relaxed">
            {t("price", {
              cost: money.cost(quote.total_usd, locale),
              perRound: money.cost(quote.per_round_usd, locale),
              rounds: quote.max_iterations,
              limit: money.cost(typed > 0 ? limit : sessionLimit(quote), locale),
            })}
          </p>
          {Number(quote.search_usd) > 0 && (
            <p className="text-muted-foreground text-xs">
              {ts("quote", {
                search: money.cost(quote.search_usd, locale),
                check: money.cost(quote.check_usd, locale),
              })}
            </p>
          )}
          <div className="max-w-xs space-y-1.5">
            <Label htmlFor="skill-improvement-limit">
              {t("limit", { currency: money.currency ?? "—" })}
            </Label>
            <MonetaryInput
              id="skill-improvement-limit"
              monetary={monetary}
              field="budget_usd"
              disabled={start.isPending}
              value={limit}
              onValueChange={setTypedLimit}
            />
            <p className="text-muted-foreground text-xs">{t("limitHint")}</p>
          </div>
        </div>
        {belowEstimate && (
          <p role="alert" className="text-sm">
            {t("belowEstimate", { cost: money.cost(quote.total_usd, locale) })}
          </p>
        )}
        {!quote.affordable && quote.reason === null && (
          <p role="alert" className="text-sm">
            {t("unaffordable")}
          </p>
        )}
        {refusal !== null && (
          <p role="alert" className="text-destructive text-sm">
            {refusal}
          </p>
        )}
        <Button
          className="w-full sm:w-auto"
          disabled={
            start.isPending ||
            !quote.affordable ||
            quote.reason !== null ||
            !(typed > 0) ||
            belowEstimate ||
            searchBlocked
          }
          loading={start.isPending}
          onClick={() => void begin()}
        >
          {t("start")}
        </Button>
      </div>
    </SectionCard>
  );
}
