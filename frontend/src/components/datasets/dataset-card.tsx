"use client";

import { useState } from "react";
import Link from "next/link";
import { FlaskConical, Play, Puzzle, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { ScoreRing } from "@/components/evals/score-ring";
import { StartEvalDialog } from "@/components/evals/start-eval-dialog";
import { ResourceCard, ResourceCardHeader } from "@/components/ui";
import { RowActions } from "@/components/ui/row-actions";
import { ROUTES } from "@/lib/constants";
import type { DatasetResult } from "@/lib/dataset-results";
import type { Dataset } from "@/types/datasets";
import { datasetNextStep } from "./dataset-journey";

/**
 * One dataset in the gallery: its last result as a ring, what it is called and how
 * many questions it asks. Until there is a result, what is still missing before the
 * first one is said instead.
 */
export function DatasetCard({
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
  const [starting, setStarting] = useState(false);
  const next = datasetNextStep(dataset);
  return (
    <ResourceCard className="min-h-44">
      <Link
        href={ROUTES.DATASET_DETAIL(dataset.id)}
        data-tour="dataset-card-open"
        className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
        aria-label={tc("openNamed", { name: dataset.name })}
      />
      <ResourceCardHeader className="pointer-events-none">
        {result ? (
          <span
            title={result.worse ? t("result.worse") : undefined}
            className={result.worse ? "text-destructive-ink" : undefined}
          >
            <ScoreRing share={result.rate} />
            {result.worse && <span className="sr-only">{t("result.worse")}</span>}
          </span>
        ) : (
          <span className="bg-muted text-foreground grid size-12 shrink-0 place-items-center rounded-full">
            <FlaskConical className="size-5" aria-hidden />
          </span>
        )}
        <div className="min-w-0 flex-1 self-center">
          <h3 className="line-clamp-2 text-base font-semibold wrap-anywhere">{dataset.name}</h3>
        </div>
      </ResourceCardHeader>
      {dataset.description && (
        <p className="text-muted-foreground pointer-events-none mt-4 line-clamp-2 text-sm wrap-anywhere">
          {dataset.description}
        </p>
      )}
      <div className="mt-auto pt-4">
        <div className="text-muted-foreground pointer-events-none relative flex min-h-9 items-center gap-3 text-sm">
          <span>{t("questionCount", { count: dataset.case_count })}</span>
          {!result && next !== "evals" && (
            <span className="bg-muted text-foreground truncate rounded-full px-3 py-1 text-xs font-medium">
              {t(`journey.status.${next}`)}
            </span>
          )}
          <span className="pointer-events-auto ms-auto shrink-0">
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
        </div>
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
