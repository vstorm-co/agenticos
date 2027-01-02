"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { CreateDatasetDialog } from "@/components/datasets/create-dataset-dialog";
import { Button } from "@/components/ui/button";
import { useDatasets } from "@/hooks/use-datasets";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { FlaskConical } from "lucide-react";
import { CardRows } from "../primitives/card-rows";
import { StatusWord, Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/** How many a card lists; the page behind "see all" has the rest. */
const SHOWN = 4;

/**
 * The datasets changed most recently: how many cases each holds at which
 * version, and what those cases test against - good answers, bad ones, tool
 * calls, checks - and where they came from, and how many drafted cases wait for
 * a decision. The same listing the Datasets page reads, first page only; the
 * counts ride on it.
 */
export function DatasetsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.datasets");
  const tDatasets = useTranslations("datasets");
  const { can } = usePermissions();
  const [creating, setCreating] = useState(false);
  const { datasets, isLoading, error, refetch } = useDatasets({ sort: "updated", limit: SHOWN });

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : datasets.length === 0 ? (
        <WidgetEmpty
          widget="datasets"
          action={
            can(Perm.datasetsCreate) ? (
              <Button size="sm" variant="secondary" onClick={() => setCreating(true)}>
                {tDatasets("newDataset")}
              </Button>
            ) : null
          }
        />
      ) : (
        <CardRows
          rows={datasets.map((dataset) => ({
            id: dataset.id,
            mark: (
              <Tile>
                <FlaskConical aria-hidden />
              </Tile>
            ),
            title: dataset.name,
            sub: t("cases", { count: dataset.case_count }),
            href: `${ROUTES.DATASETS}/${dataset.id}${dataset.pending_proposals > 0 ? "?tab=generated" : ""}`,
            end:
              dataset.pending_proposals > 0 ? (
                <StatusWord tone="warn">
                  {t("toAccept", { count: dataset.pending_proposals })}
                </StatusWord>
              ) : null,
          }))}
        />
      )}
      {creating && <CreateDatasetDialog open onOpenChange={setCreating} />}
    </WidgetFrame>
  );
}
