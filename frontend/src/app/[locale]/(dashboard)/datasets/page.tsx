"use client";

import { UndoRow } from "@/components/ui/undo-row";
import { useRemovalStore } from "@/stores/removal-store";
import { useState } from "react";
import { FlaskConical, Lock, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { CreateDatasetDialog } from "@/components/datasets/create-dataset-dialog";
import { DatasetCard } from "@/components/datasets/dataset-card";
import { ReviewFirst } from "@/components/datasets/review-first";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import {
  Button,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { usePermissions } from "@/hooks";
import { useDatasets } from "@/hooks/use-datasets";
import { useRecentEvalRuns } from "@/hooks/use-eval-runs";
import { getErrorMessage } from "@/lib/api-error";
import { datasetResults } from "@/lib/dataset-results";
import { Perm } from "@/types/permissions";

/** How many of the newest runs the rows read their results from: the API's ceiling. */
const RESULT_RUNS = 50;

export default function DatasetsPage() {
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const search = useDebounced(query);
  const { datasets, total, isLoading, error, refetch, remove } = useDatasets({
    search,
    sort: "updated",
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const { can, isLoading: isLoadingPermissions } = usePermissions();
  const [createOpen, setCreateOpen] = useState(false);
  const undoable = useRemovalStore((state) => state.remove);
  const canCreate = can(Perm.datasetsCreate);
  // Results are the reader's to see only with `runs:view`; without it a row says
  // how far the dataset is from a run, as it does before the first one.
  const { runs } = useRecentEvalRuns(RESULT_RUNS, { enabled: can(Perm.runsView) });
  const results = datasetResults(runs);
  const isFiltering = search.trim() !== "";

  const header = (
    <PageHeader
      title={t("title")}
      description={t("pageDescription")}
      actions={
        canCreate ? (
          <Button data-phone-create data-tour="datasets-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            <span className="max-md:sr-only">{t("newDataset")}</span>
          </Button>
        ) : undefined
      }
    />
  );

  if (!isLoadingPermissions && !can(Perm.datasetsView)) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <EmptyState icon={Lock} title={t("noAccess")} description={t("noAccessBody")} />
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col space-y-4">
      {header}
      {can(Perm.runsView) && <ReviewFirst />}
      <ListCard
        layout="grid"
        fill
        data-tour="datasets-list"
        namedByPage
        empty={!isLoading && !error && !isFiltering && total === 0}
        title={t("title")}
        controls={
          isLoading || isFiltering || total > 0 ? (
            <SearchInput
              phoneDock
              value={query}
              onChange={(next) => {
                setQuery(next);
                setPage(0);
              }}
              placeholder={t("search")}
              className="sm:w-56"
            />
          ) : undefined
        }
      >
        {isLoading || isLoadingPermissions ? (
          <LoadingState variant="skeleton-cards" />
        ) : error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : datasets.length === 0 ? (
          <ListCardEmpty
            onClearFilters={
              isFiltering
                ? () => {
                    setQuery("");
                    setPage(0);
                  }
                : undefined
            }
            icon={FlaskConical}
            title={isFiltering ? t("noMatches") : canCreate ? t("empty") : t("noneShared")}
            description={
              isFiltering ? t("noMatchesBody") : canCreate ? t("emptyBody") : t("noneSharedBody")
            }
            cta={
              canCreate && !isFiltering
                ? {
                    repeatsPageCreate: true,
                    label: t("newDataset"),
                    onClick: () => setCreateOpen(true),
                  }
                : undefined
            }
          />
        ) : (
          <div className="flex flex-1 flex-col gap-4">
            <div className="rise-in grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {datasets.map((dataset) => (
                <UndoRow key={dataset.id} removalKey={`dataset:${dataset.id}`} name={dataset.name}>
                  <DatasetCard
                    dataset={dataset}
                    result={results.get(dataset.id)}
                    onDelete={() =>
                      undoable(`dataset:${dataset.id}`, () => remove.mutateAsync(dataset.id))
                    }
                  />
                </UndoRow>
              ))}
            </div>
            <Pager
              page={page}
              pageCount={Math.max(1, Math.ceil(total / PAGE_SIZE))}
              matched={total}
              total={total}
              onPage={setPage}
              counted={t("datasetCount", { count: total })}
            />
          </div>
        )}
      </ListCard>

      <CreateDatasetDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
