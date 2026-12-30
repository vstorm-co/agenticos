"use client";

import { useState } from "react";
import Link from "next/link";
import { Play, Puzzle, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { percent } from "@/components/evals/format";
import { StartEvalDialog } from "@/components/evals/start-eval-dialog";
import { RowActions } from "@/components/ui/row-actions";
import { ROUTES } from "@/lib/constants";
import type { DatasetResult } from "@/lib/dataset-results";
import { cn } from "@/lib/utils";
import type { Dataset } from "@/types/datasets";
import { datasetNextStep } from "./dataset-journey";

/**
 * One dataset in the list: what it is called, how many questions it asks, and
 * how the agent did last time. Until there is a result, what is still missing
 * before the first one stands in its place.
 */
export function DatasetRow({
  dataset,
  result,
  onDelete,
}: {
  dataset: Dataset;
  /** The newest finished eval run on it, where the reader may see one. */
  result?: DatasetResult;
  onDelete: () => void;
}) {
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const tEvals = useTranslations("evals");
  const locale = useLocale();
  const [starting, setStarting] = useState(false);
  const next = datasetNextStep(dataset);
  return (
    <div className="hover:bg-foreground/3 relative flex min-h-16 min-w-0 items-center gap-4 rounded-xl px-3 py-2 transition-colors">
      <Link
        href={ROUTES.DATASET_DETAIL(dataset.id)}
        data-tour="dataset-card-open"
        className="focus-visible:ring-ring absolute inset-0 rounded-xl outline-none focus-visible:ring-2"
        aria-label={tc("openNamed", { name: dataset.name })}
      />
      <div className="pointer-events-none min-w-0 flex-1">
        <p className="truncate text-base font-medium" title={dataset.name}>
          {dataset.name}
        </p>
        <p className="text-muted-foreground text-sm">
          {t("questionCount", { count: dataset.case_count })}
        </p>
      </div>
      {result ? (
        <span
          title={result.worse ? t("result.worse") : undefined}
          className={cn(
            "pointer-events-none text-xl font-semibold tracking-tight tabular-nums",
            result.worse && "text-destructive-ink",
          )}
        >
          {percent(result.rate, locale)}
          {result.worse && <span className="sr-only"> {t("result.worse")}</span>}
        </span>
      ) : (
        next !== "evals" && (
          <span className="text-muted-foreground pointer-events-none text-sm">
            {t(`journey.status.${next}`)}
          </span>
        )
      )}
      <span className="relative flex w-9 shrink-0 justify-end">
        <RowActions
          name={dataset.name}
          actions={[
            dataset.can_run &&
              next === "evals" && {
                key: "run",
                label: tEvals("start"),
                icon: Play,
                onSelect: () => setStarting(true),
              },
            !!dataset.skill_id && {
              key: "skill",
              label: t("skillTestSet"),
              icon: Puzzle,
              href: `${ROUTES.SKILL_DETAIL(dataset.skill_id)}#test-questions`,
            },
            dataset.can_edit && {
              key: "delete",
              label: tc("delete"),
              icon: Trash2,
              destructive: true,
              onSelect: onDelete,
            },
          ]}
        />
      </span>
      {starting && (
        <StartEvalDialog
          agentId={result?.agentId ?? null}
          datasetId={dataset.id}
          onOpenChange={setStarting}
        />
      )}
    </div>
  );
}
