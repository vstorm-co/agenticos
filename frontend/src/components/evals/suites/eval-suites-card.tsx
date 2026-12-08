"use client";

import { useState } from "react";
import { Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { useEvalSuites } from "@/hooks/use-eval-suites";
import { useRowFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import { SuiteFormDialog } from "./suite-form-dialog";
import { SuiteRow } from "./suite-row";

const SUITE_TYPES = ["eval_suite"] as const;
const NO_TYPES = [] as const;

/**
 * The agent's eval suites, under its runs on the Evals tab: each dataset it is
 * held to, when that runs on its own, what a result must meet, and how it last
 * came out.
 *
 * The description already says what a suite does, so having none is one line
 * rather than a panel pushing the runs below the fold. `canManage` hides the
 * create button and each row's actions for a caller who may not save a suite;
 * the server refuses them anyway. A suite housekeeping suggests running on change
 * only carries its suggestion, which closes once it no longer runs on a schedule.
 */
export function EvalSuitesCard({ agentId, canManage }: { agentId: string; canManage: boolean }) {
  const t = useTranslations("evals.suites");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const { suites, isPending, error, refetch } = useEvalSuites(agentId);
  const [creating, setCreating] = useState(false);
  const suggestionFor = useRowFindings(canManage ? SUITE_TYPES : NO_TYPES);
  const create = canManage && (
    <Button size="sm" variant="outline" onClick={() => setCreating(true)}>
      <Plus className="h-3.5 w-3.5" aria-hidden />
      {t("new")}
    </Button>
  );

  return (
    <Card>
      <CardHeader
        data-tour="agent-eval-suites"
        className="flex flex-col items-start justify-between gap-3 space-y-0 sm:flex-row sm:gap-4"
      >
        <div className="flex min-w-0 items-center gap-1">
          <CardTitle>{t("title")}</CardTitle>
          <ContextHelp>{t("description")}</ContextHelp>
        </div>
        {suites.length > 0 && create}
      </CardHeader>
      <CardContent className="space-y-3">
        {isPending ? (
          <LoadingState variant="skeleton-list" rows={2} />
        ) : error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : suites.length === 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-muted-foreground text-sm">{t("empty.line")}</p>
            {create}
          </div>
        ) : (
          suites.map((suite) => (
            <SuiteRow
              key={suite.id}
              suite={suite}
              canManage={canManage}
              finding={suggestionFor("eval_suite", {
                id: suite.id,
                is_active: suite.is_active && suite.schedule !== null,
              })}
            />
          ))
        )}
      </CardContent>
      {creating && <SuiteFormDialog agentId={agentId} onOpenChange={setCreating} />}
    </Card>
  );
}
