"use client";

import { useTranslations } from "next-intl";

import { suiteState, type SuiteState } from "@/components/evals/suites/suite-format";
import { useVisibleEvalSuites } from "@/hooks/use-eval-suites";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { AgentFace } from "../agent-face";
import { CardRows } from "../primitives/card-rows";
import { StatusWord } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/** How many a card lists; each agent's Evals tab has the rest. */
const SHOWN = 4;

/** The order a reader scans them in: what needs looking at first. */
const ORDER: SuiteState[] = ["failing", "waiting", "passing", "paused"];

/**
 * The organization's eval suites at a glance: how many pass, fail, wait for
 * their first run or are paused, and the ones needing a look first - each one
 * click from its agent's Evals tab. Counted, not charted: a handful of suites
 * is a handful of numbers.
 */
export function EvalSuitesWidget({ title, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.eval-suites");
  const tSuites = useTranslations("evals.suites");
  const { suites, isLoading, error, refetch } = useVisibleEvalSuites();
  const shown = [...suites]
    .sort((a, b) => ORDER.indexOf(suiteState(a)) - ORDER.indexOf(suiteState(b)))
    .slice(0, SHOWN);

  return (
    <WidgetFrame title={title} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : suites.length === 0 ? (
        <WidgetEmpty widget="eval-suites" />
      ) : (
        <CardRows
          rows={shown.map((suite) => ({
            id: suite.id,
            mark: <AgentFace agentId={suite.agent_id} className="size-8" />,
            title: suite.name,
            sub: suite.agent_name,
            href: `${ROUTES.AGENTS}/${suite.agent_id}?tab=evals`,
            end: suite.last_result ? (
              <StatusWord tone={suiteState(suite) === "failing" ? "err" : "ok"}>
                {tSuites(`status.${suite.last_result.status}`)}
              </StatusWord>
            ) : (
              <StatusWord tone="neutral">{t("never")}</StatusWord>
            ),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
