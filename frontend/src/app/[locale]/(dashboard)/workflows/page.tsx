"use client";

import { ProjectFilter } from "@/components/projects/project-filter";

import { CatalogLoading } from "@/components/states/catalog-loading";

import { useMemo, useState } from "react";
import { ListFilters } from "@/components/ui/list-filters";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ArrowDownWideNarrow, Activity, Library, Plus, Upload } from "lucide-react";
import { WorkflowIcon as Workflow } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { HIDDEN, HiddenByYou, HousekeepingBanner, ReviewFilter } from "@/components/housekeeping";
import {
  Button,
  ListCard,
  ListCardEmpty,
  Pager,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  useListControls,
} from "@/components/ui";
import { WorkflowCard } from "@/components/workflows/workflow-card";
import { WorkflowImportEntryDialog } from "@/components/workflows/bundle-import-dialog";
import { WorkflowTemplateDialog } from "@/components/workflows/workflow-template-dialog";
import { WorkflowCreateDialog } from "@/components/workflows/workflow-create-dialog";
import {
  DeleteWorkflowDialog,
  useWorkflowReviewActions,
} from "@/components/workflows/workflow-review";
import type { WorkflowCreateChoice } from "@/components/workflows/workflow-create-dialog";
import { usePermissions, useWorkflowActions, useWorkflows } from "@/hooks";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { StatusDot } from "@/components/agents/status-badge";
import { ROUTES } from "@/lib/constants";
import { stillApplies } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { WorkflowRead, WorkflowStatus } from "@/lib/workflows/types";

/** A status, or what housekeeping suggests reviewing - the one kept in the URL as `?show=review`. */
type Filter = "all" | WorkflowStatus | "review" | "hidden";
type Sort = "edited" | "name" | "created";

const STATES: readonly WorkflowStatus[] = ["draft", "published", "archived"];
const STATUSES: readonly Filter[] = ["all", ...STATES];
const SORTS: readonly Sort[] = ["edited", "name", "created"];
const WORKFLOW_TYPES = ["workflow"] as const;
const FILTER_DOT: Record<WorkflowStatus, string> = {
  published: "bg-success",
  draft: "bg-warning",
  archived: "bg-muted-foreground/50",
};
const ALL_TAGS = "__all__";

function parseFilter(value: string | null): Filter {
  return STATUSES.includes(value as Filter) ? (value as Filter) : "all";
}

function parseSort(value: string | null): Sort {
  return SORTS.includes(value as Sort) ? (value as Sort) : "edited";
}

/** Newest first for the two times, A to Z for the name. */
function compare(sort: Sort): (a: WorkflowRead, b: WorkflowRead) => number {
  if (sort === "name") return (a, b) => a.name.localeCompare(b.name);
  const at = (workflow: WorkflowRead) =>
    (sort === "created" ? workflow.created_at : (workflow.updated_at ?? workflow.created_at)) ?? "";
  return (a, b) => at(b).localeCompare(at(a));
}

/**
 * The workflows list — draft / published / archived, like the agents list.
 *
 * Lists what the caller can see, filters by status, and offers a permission-gated
 * create (blank canvas or a template) and per-row duplicate. Both creation paths
 * seed a new workflow's draft and route straight into the editor.
 */
export default function WorkflowsPage() {
  const t = useTranslations("pages.workflows");
  const router = useRouter();
  const { can, isLoading: permissionsLoading } = usePermissions();
  const canCreate = can(Perm.workflowsCreate);
  const [projectId, setProjectId] = useUrlState("project");
  // Gate the list query so a caller without workflows:view never hits the network
  // for a list a refusal would answer — not fetched, not a 403 in the log (#1787 F3).
  const { workflows, isLoading, error, refetch, create, duplicate } = useWorkflows({
    projectId,
    enabled: can(Perm.workflowsView),
  });

  const loading = isLoading || permissionsLoading;
  const actions = useWorkflowActions();
  const canEdit = can(Perm.workflowsEdit);

  // Kept in the URL, so a reload - or a link someone was sent - shows the same list.
  const [filterParam, setFilterParam] = useUrlState("status");
  const [sortParam, setSortParam] = useUrlState("sort");
  const [tagParam, setTagParam] = useUrlState("tag");
  const [queryParam, setQueryParam] = useUrlState("q");
  const [shown, setShown] = useUrlState("show");
  const reviewing = shown === "review";
  const hiding = shown === HIDDEN;
  const filter: Filter = reviewing || hiding ? shown : parseFilter(filterParam);
  const sort = parseSort(sortParam);
  const [createOpen, setCreateOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [initial, setInitial] = useState<WorkflowCreateChoice>();
  const [importOpen, setImportOpen] = useState(false);
  const reviewActions = useWorkflowReviewActions();
  const suggestions = useHousekeepingFindings(WORKFLOW_TYPES);
  const [pendingDelete, setPendingDelete] = useState<WorkflowRead | null>(null);
  // A workflow is never paused by housekeeping, only archived.
  const findingOf = (workflow: WorkflowRead) => {
    const finding = suggestions.findingFor("workflow", workflow.id);
    return finding &&
      stillApplies(finding, {
        active: true,
        archived: workflow.status === "archived",
        published: workflow.current_version_id !== null,
      })
      ? finding
      : undefined;
  };

  const tags = useMemo(
    () => [...new Set(workflows.flatMap((workflow) => workflow.tags))].sort(),
    [workflows],
  );
  // Status and tag narrow the list before the search does; the order is applied last.
  const narrowed = workflows
    .filter((workflow) =>
      reviewing
        ? findingOf(workflow) !== undefined
        : filter === "all" || workflow.status === filter,
    )
    .filter((workflow) => tagParam === null || workflow.tags.includes(tagParam))
    .sort(compare(sort));

  // Search and paging both run over the *whole* registry the hook walked, so a
  // search still finds a workflow on what would have been a later page (#1787).
  const list = useListControls({
    items: narrowed,
    query: queryParam ?? "",
    onQueryChange: (next) => setQueryParam(next === "" ? null : next),
    matches: (workflow, needle) =>
      workflow.name.toLowerCase().includes(needle) ||
      (workflow.description ?? "").toLowerCase().includes(needle) ||
      workflow.tags.some((tag) => tag.includes(needle)),
  });
  const filtersActive =
    projectId !== null || filter !== "all" || tagParam !== null || (queryParam ?? "") !== "";

  const onFilter = (value: Filter) => {
    setShown(value === "review" || value === HIDDEN ? value : null);
    if (value !== "review" && value !== HIDDEN) setFilterParam(value === "all" ? null : value);
    list.setPage(0);
  };
  const nothingToReview =
    reviewing && projectId === null && tagParam === null && (queryParam ?? "") === "";
  const clearFilters = () => {
    setProjectId(null);
    setShown(null);
    setFilterParam(null);
    setTagParam(null);
    setQueryParam(null);
    list.setPage(0);
  };

  const onChoose = (choice: WorkflowCreateChoice) =>
    create.mutate(choice, {
      onSuccess: (workflow) => {
        setCreateOpen(false);
        router.push(ROUTES.WORKFLOW_DETAIL(workflow.id));
      },
    });

  const onDuplicate = (workflow: WorkflowRead) =>
    duplicate.mutate(
      { sourceId: workflow.id, name: t("copyOfName", { name: workflow.name }) },
      { onSuccess: (created) => router.push(ROUTES.WORKFLOW_DETAIL(created.id)) },
    );

  const statusControls = (
    <div
      data-phone-search
      data-tour="workflows-list"
      className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
    >
      <SearchInput
        className="min-w-0 flex-1 md:flex-none max-md:[&_input]:h-11"
        value={queryParam ?? ""}
        onChange={(next) => {
          setQueryParam(next === "" ? null : next);
          list.setPage(0);
        }}
        placeholder={t("searchPlaceholder")}
      />
      <ListFilters
        compact
        mobilePopover
        desktopInline={{
          controls: (
            <>
              <ReviewFilter
                value={filter}
                onValueChange={(value) => onFilter(value as Filter)}
                options={[
                  { value: "all", label: t("filter.all") },
                  // The colours of the cards' rings: the filter is their legend.
                  ...STATES.map((value) => ({
                    value,
                    label: (
                      <span className="inline-flex items-center gap-2">
                        <StatusDot className={cn("size-2", FILTER_DOT[value])} />
                        {t(`filter.${value}`)}
                      </span>
                    ),
                  })),
                ]}
                resourceTypes={WORKFLOW_TYPES}
                hidden
                aria-label={t("filterByStatus")}
              />
              <ProjectFilter value={projectId} onChange={setProjectId} fullLabel />
            </>
          ),
          active: Number(filter !== "all") + Number(projectId !== null),
        }}
        active={Number(tagParam !== null) + Number(sort !== "edited")}
      >
        {tags.length > 0 && (
          <Select
            value={tagParam ?? ALL_TAGS}
            onValueChange={(value) => {
              setTagParam(value === ALL_TAGS ? null : value);
              list.setPage(0);
            }}
          >
            <SelectTrigger size="sm" className="w-36" aria-label={t("filterByTag")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_TAGS}>{t("allTags")}</SelectItem>
              {tags.map((tag) => (
                <SelectItem key={tag} value={tag}>
                  {tag}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <Select
          value={sort}
          onValueChange={(value) => setSortParam(value === "edited" ? null : value)}
        >
          <SelectTrigger
            size="sm"
            icon={ArrowDownWideNarrow}
            className="w-40"
            aria-label={t("sortBy")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {SORTS.map((value) => (
              <SelectItem key={value} value={value}>
                {t(`sort.${value}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </ListFilters>
    </div>
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader
        title={t("title")}
        description={t("description")}
        // One action in the header; the rest wait behind the page menu, and the
        // empty list offers a template beside a blank workflow itself.
        menu={[
          canCreate && {
            kind: "item",
            label: t("templateLibrary"),
            icon: Library,
            onSelect: () => setTemplatesOpen(true),
            disabled: create.isPending,
          },
          canCreate && {
            kind: "item",
            label: t("importWorkflow"),
            icon: Upload,
            onSelect: () => setImportOpen(true),
          },
          { kind: "link", label: t("allRuns"), icon: Activity, href: ROUTES.WORKFLOW_ALL_RUNS },
        ]}
        actions={
          canCreate && (
            <Button
              data-phone-create
              onClick={() => {
                setInitial(undefined);
                setCreateOpen(true);
              }}
              disabled={create.isPending}
              data-tour="workflows-new"
            >
              <Plus className="h-4 w-4" />
              <span className="max-md:sr-only">{t("newWorkflow")}</span>
            </Button>
          )
        }
      />

      <HousekeepingBanner
        list="workflows"
        resourceTypes={WORKFLOW_TYPES}
        onReview={() => onFilter("review")}
      />

      <ListCard
        fill
        aria-label={t("catalog")}
        namedByPage
        layout="grid"
        title={t("catalog")}
        counted={
          loading || hiding
            ? null
            : list.matched === list.total
              ? t("shownCount", { count: list.total })
              : t("shownOfTotal", { visible: list.matched, total: list.total })
        }
        controls={<div className="flex min-w-0 flex-wrap items-center gap-2">{statusControls}</div>}
      >
        {hiding ? (
          <HiddenByYou resourceTypes={WORKFLOW_TYPES} />
        ) : loading || (reviewing && suggestions.isLoading) ? (
          <CatalogLoading kind="resource" />
        ) : (error && workflows.length === 0) || (reviewing && suggestions.error) ? (
          <ListCardEmpty
            error={error ?? suggestions.error}
            onRetry={() => {
              void refetch();
              if (reviewing) suggestions.refetch();
            }}
          />
        ) : list.matched === 0 && nothingToReview ? (
          <ListCardEmpty
            onClearFilters={clearFilters}
            icon={Workflow}
            title={t("nothingToReview")}
            description={t("nothingToReviewDescription")}
          />
        ) : list.matched === 0 ? (
          <ListCardEmpty
            onClearFilters={filtersActive ? clearFilters : undefined}
            icon={Workflow}
            title={filtersActive ? t("nothingMatches") : t("noWorkflowsYet")}
            description={
              filtersActive
                ? t("noWorkflowHereMatches")
                : canCreate
                  ? t("createFirst")
                  : t("nobodyHasShared")
            }
            alternative={
              canCreate
                ? {
                    label: (
                      <>
                        <Library className="size-4" aria-hidden />
                        {t("startFromTemplate")}
                      </>
                    ),
                    onClick: () => setTemplatesOpen(true),
                  }
                : undefined
            }
            cta={
              canCreate
                ? {
                    repeatsPageCreate: true,
                    label: (
                      <>
                        <Plus className="size-4" aria-hidden />
                        {t("newWorkflow")}
                      </>
                    ),
                    onClick: () => {
                      setInitial(undefined);
                      setCreateOpen(true);
                    },
                  }
                : undefined
            }
          />
        ) : (
          <div className="space-y-4">
            <div className="phone-catalog grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {list.visible.map((workflow) => {
                const finding = findingOf(workflow);
                return (
                  <WorkflowCard
                    key={workflow.id}
                    workflow={workflow}
                    canCreate={canCreate}
                    canEdit={canEdit}
                    busy={duplicate.isPending && duplicate.variables?.sourceId === workflow.id}
                    review={
                      finding && {
                        finding,
                        actions: reviewActions(finding, {
                          onArchive: () => actions.archive.mutate(workflow.id),
                          onDelete: () => setPendingDelete(workflow),
                        }),
                      }
                    }
                    onDuplicate={() => onDuplicate(workflow)}
                    onArchive={() => actions.archive.mutate(workflow.id)}
                    onRestore={() => actions.unarchive.mutate(workflow.id)}
                    onDelete={() => actions.remove.mutateAsync(workflow.id)}
                  />
                );
              })}
            </div>
            {list.pageCount > 1 && (
              <Pager
                page={list.page}
                pageCount={list.pageCount}
                matched={list.matched}
                total={list.total}
                onPage={list.setPage}
                counted={t("shownCount", { count: list.total })}
              />
            )}
          </div>
        )}
      </ListCard>

      {pendingDelete && (
        <DeleteWorkflowDialog
          name={pendingDelete.name}
          pending={actions.remove.isPending}
          onClose={() => setPendingDelete(null)}
          onConfirm={() =>
            actions.remove.mutate(pendingDelete.id, { onSettled: () => setPendingDelete(null) })
          }
        />
      )}
      <WorkflowImportEntryDialog open={importOpen} onOpenChange={setImportOpen} />
      <WorkflowTemplateDialog
        open={templatesOpen}
        onOpenChange={setTemplatesOpen}
        canProvisionTables={can(Perm.tablesCreate) && can(Perm.tablesView) && can(Perm.tablesEdit)}
        onChoose={(choice) => {
          setInitial(choice);
          setTemplatesOpen(false);
          setCreateOpen(true);
        }}
      />
      <WorkflowCreateDialog
        key={`${createOpen}-${initial?.name ?? "blank"}`}
        initial={initial}
        open={createOpen}
        onOpenChange={setCreateOpen}
        onChoose={onChoose}
        busy={create.isPending}
      />
    </div>
  );
}
