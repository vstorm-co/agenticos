"use client";

import { useListSize } from "@/hooks/use-list-size";
import { useState } from "react";
import { FlaskConical, Lock, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { CreateDatasetDialog } from "@/components/datasets/create-dataset-dialog";
import { DatasetCard } from "@/components/datasets/dataset-card";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { EmptyState, ErrorState } from "@/components/states";
import {
  Button,
  ConfirmDialog,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { useAgents, usePermissions } from "@/hooks";
import { useDatasets } from "@/hooks/use-datasets";
import { useRecentEvalRuns } from "@/hooks/use-eval-runs";
import { getErrorMessage } from "@/lib/api-error";
import { datasetResults } from "@/lib/dataset-results";
import type { Dataset } from "@/types/datasets";
import { Perm } from "@/types/permissions";

/** How many of the newest runs the cards read their results from: the API's ceiling. */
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
  const [pendingDelete, setPendingDelete] = useState<Dataset | null>(null);
  const canCreate = can(Perm.datasetsCreate);
  // Results are the reader's to see only with `runs:view`; without it a card says
  // how far the dataset is from a run, as it does before the first one.
  const { runs } = useRecentEvalRuns(RESULT_RUNS, { enabled: can(Perm.runsView) });
  const results = datasetResults(runs);
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const agentNames = new Map(agents.map((agent) => [agent.id, agent.name]));
  const isFiltering = search.trim() !== "";
  useListSize("dataset", isLoading || error || isFiltering ? undefined : total);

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
          <CatalogLoading kind="dataset" />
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
            <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {datasets.map((dataset) => (
                <DatasetCard
                  key={dataset.id}
                  dataset={dataset}
                  result={results.get(dataset.id)}
                  agentName={agentNames.get(results.get(dataset.id)?.agentId ?? "")}
                  onDelete={() => setPendingDelete(dataset)}
                />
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

      {pendingDelete !== null && (
        <ConfirmDialog
          open
          onOpenChange={() => setPendingDelete(null)}
          title={tc("deleteNamedConfirm", { name: pendingDelete.name })}
          description={t("deleteBody")}
          confirmLabel={tc("delete")}
          destructive
          loading={remove.isPending}
          onConfirm={async () => {
            await remove.mutateAsync(pendingDelete.id);
            setPendingDelete(null);
          }}
        />
      )}
    </div>
  );
}
