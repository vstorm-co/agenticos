"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { useState } from "react";
import Link from "next/link";
import { Building2, FlaskConical, Lock, Play, Puzzle, Trash2, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { percent } from "@/components/evals/format";
import { StartEvalDialog } from "@/components/evals/start-eval-dialog";

import { Button, ResourceCard, ResourceCardHeader, ResourceCardDescription } from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { StatusRing, type RingTone } from "@/components/ui/status-ring";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import type { DatasetResult } from "@/lib/dataset-results";
import { cn, timeAgo } from "@/lib/utils";
import { DatasetIcon } from "./dataset-chip";
import { datasetNextStep, type DatasetNextStep } from "./dataset-journey";
import type { Dataset } from "@/types/datasets";

const VISIBILITY_ICON = { org: Building2, team: Users, private: Lock } as const;

/** Ready to run once its cases are graded; until then it is still being written. */
const STEP_RING: Record<DatasetNextStep, RingTone> = {
  cases: "draft",
  grading: "draft",
  evals: "live",
};

interface DatasetCardProps {
  dataset: Dataset;
  /** The newest finished eval run on it, where the reader may see one. */
  result?: DatasetResult;
  agentName?: string;
  onDelete: () => void;
}

/** The last result large, with the runs before it as bars. */
function ResultPreview({ result }: { result: DatasetResult }) {
  const t = useTranslations("datasets");
  const locale = useLocale();
  return (
    <span className="text-foreground flex h-full items-center justify-center gap-7">
      <span className="text-center">
        <span className="block text-4xl font-semibold tracking-tight tabular-nums">
          {percent(result.rate, locale)}
        </span>
        <span className="text-foreground/70 mt-1 block text-xs">{t("result.correct")}</span>
      </span>
      {result.trend.length > 1 && (
        <span className="flex h-14 items-end gap-1.5">
          {result.trend.map((rate, index) => (
            <span
              key={index}
              style={{ height: `${Math.max(rate * 100, 4)}%` }}
              className={cn(
                "w-2.5 rounded-t-sm",
                index === result.trend.length - 1 ? "bg-foreground" : "bg-foreground/30",
              )}
            />
          ))}
        </span>
      )}
    </span>
  );
}

/**
 * One dataset in the list - the agents gallery's card, for a dataset: what it is
 * called and its last result, or how many cases it holds until there is one. What
 * is still missing before an eval run is one quiet word at the foot, and a phone's
 * row says it as a ring.
 */
export function DatasetCard({ dataset, result, agentName, onDelete }: DatasetCardProps) {
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const tEvals = useTranslations("evals");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const [starting, setStarting] = useState(false);
  const VisibilityIcon = VISIBILITY_ICON[dataset.visibility];
  const next = datasetNextStep(dataset);
  const ring = (
    <StatusRing quietLive tone={STEP_RING[next]} label={t(`journey.status.${next}`)} shape="tile">
      <DatasetIcon tone="gray" icon={FlaskConical} className="size-10 rounded-xl" />
    </StatusRing>
  );
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={dataset.name}
        href={ROUTES.DATASET_DETAIL(dataset.id)}
        data-tour="dataset-card-open"
        label={tc("openNamed", { name: dataset.name })}
        avatar={ring}
        access={{ icon: VisibilityIcon, label: t(`visibility.${dataset.visibility}`) }}
        actions={
          dataset.skill_id ? (
            <Link
              href={`${ROUTES.SKILL_DETAIL(dataset.skill_id)}#test-questions`}
              className="inline-flex min-h-11 items-center gap-1 text-sm"
            >
              <Puzzle className="size-4" aria-hidden />
              {t("skillTestSet")}
            </Link>
          ) : undefined
        }
      />
    );
  }

  return (
    <ResourceCard className="group min-h-52">
      <Link
        href={ROUTES.DATASET_DETAIL(dataset.id)}
        data-tour="dataset-card-open"
        className="focus-visible:ring-ring absolute inset-0 rounded-xl outline-none focus-visible:ring-2"
        aria-label={tc("openNamed", { name: dataset.name })}
      />
      <PreviewBand
        tint={seedPastel(dataset.id)}
        chip={result?.worse && <PreviewChip tone="draft">{t("result.worse")}</PreviewChip>}
      >
        {result ? (
          <ResultPreview result={result} />
        ) : (
          <span className="text-foreground flex h-full items-center justify-center text-2xl font-semibold tracking-tight">
            {next === "cases"
              ? t("journey.status.cases")
              : t("caseCount", { count: dataset.case_count })}
          </span>
        )}
      </PreviewBand>
      <ResourceCardHeader className="pointer-events-none">
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className="text-foreground line-clamp-2 text-base font-semibold break-words">
            {dataset.name}
          </p>
          <p className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-1.5 text-xs">
            <span
              role="img"
              aria-label={t(`visibility.${dataset.visibility}`)}
              title={t(`visibility.${dataset.visibility}`)}
            >
              <VisibilityIcon className="size-3 shrink-0" aria-hidden />
            </span>
            {result ? (
              <span>
                {t("caseCount", { count: dataset.case_count })} ·{" "}
                {t("result.lastRun", { when: timeAgo(result.at, tTime, locale) })}
              </span>
            ) : (
              <span>{t(`visibility.${dataset.visibility}`)}</span>
            )}
          </p>
        </div>
      </ResourceCardHeader>
      {dataset.description && (
        <ResourceCardDescription className="pointer-events-none mt-3 mb-0 line-clamp-2">
          {dataset.description}
        </ResourceCardDescription>
      )}
      {/* One row for who was measured and the card's own controls, not a row each. */}
      <div className="text-muted-foreground relative mt-auto flex min-h-8 min-w-0 items-center gap-2 pt-4 text-xs">
        {dataset.skill_id ? (
          <Link
            href={`${ROUTES.SKILL_DETAIL(dataset.skill_id)}#test-questions`}
            className="hover:text-foreground inline-flex min-w-0 items-center gap-1 underline-offset-4 hover:underline"
          >
            <Puzzle className="h-3.5 w-3.5 shrink-0" aria-hidden />
            <span className="truncate">{t("skillTestSet")}</span>
          </Link>
        ) : (
          result &&
          agentName && (
            <span className="text-foreground pointer-events-none flex min-w-0 items-center gap-2 text-sm">
              <AgentFace agentId={result.agentId} className="size-7" />
              <span className="truncate">{agentName}</span>
            </span>
          )
        )}
        {!result && next === "grading" && !dataset.skill_id && (
          <span className="truncate">{t("journey.status.grading")}</span>
        )}
        <span className="ms-auto flex shrink-0 items-center gap-1">
          {dataset.can_edit && (
            <Button
              variant="destructive-ghost"
              size="icon"
              aria-label={tc("deleteNamed", { name: dataset.name })}
              onClick={onDelete}
              className="hover-reveal size-8"
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          )}
          {dataset.can_run && next === "evals" && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setStarting(true)}
              aria-label={t("result.runNamed", { name: dataset.name })}
            >
              <Play className="size-3.5" aria-hidden />
              {tEvals("start")}
            </Button>
          )}
        </span>
      </div>
      {starting && (
        <StartEvalDialog
          agentId={result?.agentId ?? null}
          datasetId={dataset.id}
          onOpenChange={setStarting}
        />
      )}
    </ResourceCard>
  );
}
