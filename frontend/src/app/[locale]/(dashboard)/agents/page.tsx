"use client";

import { useUrlState } from "@/hooks/use-url-state";
import { ProjectFilter } from "@/components/projects/project-filter";

import { CatalogLoading } from "@/components/states/catalog-loading";

import { useState } from "react";
import { useMutationState } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { Bot, Library, Plus } from "lucide-react";

import { AgentCard } from "@/components/agents/agent-card";
import { AGENT_DOT, AGENT_LABEL, StatusDot } from "@/components/agents/status-badge";
import { ImportAgentDialog } from "@/components/agents/import-dialog";
import {
  AGENT_LIMIT_NOTICE_ID,
  AgentLimitNotice,
  isAtAgentLimit,
} from "@/components/agents/agent-limit-notice";
import { AgentTemplateDialog } from "@/components/agents/agent-template-dialog";
import { CreateAgentDialog } from "@/components/agents/create-agent-dialog";
import { ArchiveAgentDialog } from "@/components/agents/archive-agent-dialog";
import { DeleteAgentDialog } from "@/components/agents/delete-agent-dialog";
import {
  HIDDEN,
  HiddenByYou,
  HousekeepingBanner,
  type FindingAction,
} from "@/components/housekeeping";
import { LabelFilter } from "@/components/agents/label-filter";
import { ListFilters } from "@/components/ui/list-filters";
import { ErrorState } from "@/components/states";
import { getErrorMessage } from "@/lib/api-error";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  Alert,
  AlertDescription,
  Button,
  ListCard,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  SearchInput,
} from "@/components/ui";
import { useAgentAttention, useAgentCeiling, useAgents, usePermissions } from "@/hooks";
import { useHousekeepingFindings, useRemoveFromDraft } from "@/hooks/use-housekeeping-findings";
import type { BoundResource } from "@/lib/agent-unbind";
import { archivedBindingsOf, stillApplies, type HousekeepingFinding } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { resolvePreset } from "@/lib/dashboard/period";
import { Perm } from "@/types/permissions";
import type { Agent, AgentStatus } from "@/types/agents";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { MAX_AGENT_CATEGORIES, MAX_AGENT_TAGS } from "@/lib/agent-labels";

/** A status, or what housekeeping suggests reviewing - the one kept in the URL, `?show=review`. */
type Filter = "all" | AgentStatus | "review" | "hidden";

const FILTERS: Filter[] = ["all", "published", "draft", "archived", "review", HIDDEN];
const AGENT_TYPES = ["agent"] as const;

/** The shared list-card, with this page's count line - honest about a filter
 * narrowing the view. */
function AgentsCard({
  visible,
  total,
  controls,
  children,
}: {
  visible: number | null;
  total: number;
  controls?: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("pages.agents");
  return (
    <ListCard
      fill
      namedByPage
      layout="grid"
      title={t("catalog")}
      // The grid shows how many agents there are; a count earns its line only
      // while a filter hides some of them.
      counted={
        visible !== null && visible !== total ? t("shownOfTotal", { visible, total }) : undefined
      }
      controls={controls}
    >
      {children}
    </ListCard>
  );
}

export default function AgentsPage() {
  const tStatus = useTranslations("agents");
  const tAdmin = useTranslations("admin");
  const t = useTranslations("pages.agents");
  const tFilter = useTranslations("housekeeping.filter");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const [projectId, setProjectId] = useUrlState("project");
  const [status, setStatus] = useState<Filter>("all");
  const [shown, setShown] = useUrlState("show");
  const filter: Filter = shown === "review" || shown === HIDDEN ? shown : status;
  const setFilter = (next: Filter) => {
    setShown(next === "review" || next === HIDDEN ? next : null);
    if (next !== "review" && next !== HIDDEN) setStatus(next);
  };
  const reviewing = filter === "review";
  const [query, setQuery] = useState("");
  // The discovery facet is server-driven: it filters the whole set rather than
  // the fetched page, so it drives the request rather than the client-side filtering
  // the status and text filters do.
  const [categories, setCategories] = useState<string[]>([]);
  const [tags, setTags] = useState<string[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const tPortability = useTranslations("portability");
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const tTemplates = useTranslations("agentTemplates");
  const [pendingDelete, setPendingDelete] = useState<{ agent: Agent; draftOnly: boolean } | null>(
    null,
  );
  const me = useAuthStore((state) => state.user?.id);
  const th = useTranslations("housekeeping");
  const suggestions = useHousekeepingFindings(AGENT_TYPES);
  const unbind = useRemoveFromDraft();

  async function removeBinding(agent: Agent, resource: BoundResource) {
    try {
      await unbind.mutateAsync({ agentId: agent.id, resource });
      toast.success(th("removedFromDraft"), {
        action: {
          label: th("openAgent"),
          onClick: () => router.push(ROUTES.AGENT_DETAIL(agent.id)),
        },
      });
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }
  // An agent is never paused, only archived.
  const findingOf = (agent: Agent) => {
    const finding = suggestions.findingFor("agent", agent.id);
    return finding &&
      stillApplies(finding, {
        active: true,
        archived: agent.status === "archived",
        published: agent.current_version_id !== null,
      })
      ? finding
      : undefined;
  };
  const [pendingArchive, setPendingArchive] = useState<Agent | null>(null);

  // Archived agents are fetched only when they could be shown. The list is the
  // same query otherwise, so switching between the first three filters costs
  // nothing.
  const {
    agents,
    total,
    categoryOptions,
    tagOptions,
    isLoading,
    error,
    refetch,
    clone,
    unarchive,
  } = useAgents({
    projectId,
    includeArchived: filter === "all" || filter === "archived" || reviewing,
    categories,
    tags,
  });
  const { can } = usePermissions();
  const canCreate = can(Perm.agentsCreate);
  const { ceiling, known: ceilingKnown } = useAgentCeiling({ enabled: canCreate });
  const atLimit = isAtAgentLimit(ceiling);
  const tLimit = useTranslations("agentLimit");
  // Which agents need a look over the last thirty days - read only by whoever may see runs.
  const lately = resolvePreset("30d");
  const { agents: needingAttention } = useAgentAttention(
    { from: lately.from, to: lately.to },
    { enabled: can(Perm.runsView) },
  );
  const attention = new Map(needingAttention.map((item) => [item.agent_id, item]));

  // Any narrowing at all - the client status/text filters and the server facet.
  // A zero-match facet returns an empty page, so this is what tells "no agent
  // matched" from "no agents exist", and it gates the Clear-filters CTA.
  const narrowed =
    projectId !== null || query.trim() !== "" || categories.length > 0 || tags.length > 0;
  const filtersActive = narrowed || filter !== "all";
  const nothingToReview = reviewing && !narrowed;

  const clearFilters = () => {
    setProjectId(null);
    setFilter("all");
    setQuery("");
    setCategories([]);
    setTags([]);
  };

  const needle = query.trim().toLowerCase();
  const visible = agents
    .filter((agent) =>
      reviewing ? findingOf(agent) !== undefined : filter === "all" || agent.status === filter,
    )
    .filter(
      (agent) =>
        !needle ||
        agent.name.toLowerCase().includes(needle) ||
        agent.slug.toLowerCase().includes(needle) ||
        (agent.description ?? "").toLowerCase().includes(needle),
    );

  // The archive runs in its confirmation dialog, so the card reads it from the mutation cache.
  const archiving = useMutationState({
    filters: { mutationKey: qk.agents.archive(), status: "pending" },
    select: (mutation) => mutation.state.variables,
  });
  const removing = useMutationState({
    filters: { mutationKey: qk.agents.remove(), status: "pending" },
    select: (mutation) => mutation.state.variables,
  });
  const busyId =
    clone.isPending || unarchive.isPending
      ? (clone.variables ?? unarchive.variables)
      : [...archiving, ...removing].find((id): id is string => typeof id === "string");

  const reviewActions = (agent: Agent, finding: HousekeepingFinding): FindingAction[] => {
    const archiveAction = {
      key: "archive",
      label: th("actions.archive"),
      onSelect: () => setPendingArchive(agent),
    };
    const deleteAction = (draftOnly: boolean) => ({
      key: "delete",
      label: th("actions.delete"),
      destructive: true,
      onSelect: () => setPendingDelete({ agent, draftOnly }),
    });
    if (finding.reason_key === "archived_long") return [deleteAction(false)];
    if (finding.reason_key === "never_published" && agent.owner_user_id === me) {
      return [deleteAction(true)];
    }
    if (finding.reason_key === "archived_bindings") {
      return archivedBindingsOf(finding).map((resource) => ({
        key: `unbind-${resource.id}`,
        label: th("actions.removeFromAgent", { name: resource.name }),
        onSelect: () => void removeBinding(agent, resource),
      }));
    }
    if (finding.reason_key === "expensive_model") {
      return [
        {
          key: "model",
          label: th("actions.openModelSettings"),
          href: `${ROUTES.AGENT_DETAIL(agent.id)}?focus=model`,
        },
      ];
    }
    return [archiveAction];
  };

  const inlineFilters = (
    <>
      <ProjectFilter value={projectId} onChange={setProjectId} fullLabel />
      <div className="contents max-md:flex max-md:flex-col max-md:gap-1">
        <span className="text-muted-foreground text-xs md:hidden" aria-hidden>
          {t("filterByStatus")}
        </span>
        <Select value={filter} onValueChange={(value) => setFilter(value as Filter)}>
          <SelectTrigger
            size="sm"
            className="touch:min-h-11 w-32 sm:w-36"
            aria-label={t("filterByStatus")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {FILTERS.map((entry) => (
              <SelectItem key={entry} value={entry}>
                {entry === "all" ? (
                  tAdmin("all")
                ) : entry === "review" ? (
                  t("filterToReview")
                ) : entry === HIDDEN ? (
                  tFilter("hidden")
                ) : (
                  // The colours the cards' avatar rings use: the filter is their legend.
                  <span className="inline-flex items-center gap-2">
                    <StatusDot className={cn("size-2", AGENT_DOT[entry])} />
                    {tStatus(AGENT_LABEL[entry])}
                  </span>
                )}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    </>
  );
  const hasLabels =
    categoryOptions.length > 0 || tagOptions.length > 0 || categories.length > 0 || tags.length > 0;

  const galleryControls = (
    <div
      data-phone-search
      data-tour="agents-filters"
      className="flex min-w-0 flex-wrap items-center gap-2"
    >
      <SearchInput
        value={query}
        onChange={setQuery}
        placeholder={t("searchAgents2")}
        className="min-w-0 max-md:flex-1 max-md:[&_input]:h-11"
      />
      <ListFilters
        compact
        mobilePopover
        active={categories.length + tags.length}
        desktopInline={{
          controls: inlineFilters,
          active: Number(projectId !== null) + Number(filter !== "all"),
        }}
      >
        {hasLabels && (
          <div className="grid w-full grid-cols-1 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center max-sm:[&>button]:w-full max-sm:[&>button]:justify-between">
            <LabelFilter
              options={categoryOptions}
              selected={categories}
              onChange={setCategories}
              ariaLabel={t("filterByCategory")}
              allLabel={t("allCategories")}
              countLabel={(count) => t("categoryCount", { count })}
              clearLabel={t("clearFilter")}
              max={MAX_AGENT_CATEGORIES}
            />
            <LabelFilter
              options={tagOptions}
              selected={tags}
              onChange={setTags}
              ariaLabel={t("filterByTag")}
              allLabel={t("allTags")}
              countLabel={(count) => t("tagCount", { count })}
              clearLabel={t("clearFilter")}
              max={MAX_AGENT_TAGS}
            />
          </div>
        )}
      </ListFilters>
    </div>
  );

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("agents")}
        description={t("agentConfigurationNotCode")}
        secondaryActions={
          canCreate ? (
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                disabled={!ceilingKnown || atLimit}
                onClick={() => setImportOpen(true)}
              >
                {tPortability("importTitle")}
              </Button>
              <Button
                variant="outline"
                data-tour="agents-templates"
                disabled={!ceilingKnown}
                onClick={() => setTemplatesOpen(true)}
              >
                <Library className="h-4 w-4" />
                {tTemplates("browse")}
              </Button>
            </div>
          ) : undefined
        }
        actions={
          canCreate ? (
            <Button
              data-phone-create
              data-tour="agents-new"
              disabled={!ceilingKnown || atLimit}
              aria-describedby={atLimit ? AGENT_LIMIT_NOTICE_ID : undefined}
              onClick={() => setCreateOpen(true)}
            >
              <Plus className="h-4 w-4" />
              <span className="max-md:sr-only">{t("newAgent")}</span>
            </Button>
          ) : undefined
        }
      />

      {canCreate && atLimit ? (
        <AgentLimitNotice ceiling={ceiling} id={AGENT_LIMIT_NOTICE_ID} />
      ) : null}

      <HousekeepingBanner
        list="agents"
        resourceTypes={AGENT_TYPES}
        onReview={() => setFilter("review")}
      />

      {error && agents.length > 0 && (
        <Alert variant="destructive">
          <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
            <span>{getErrorMessage(error, tErrors)}</span>
            <Button variant="outline" size="sm" onClick={() => void refetch()}>
              {tc("retry")}
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {/* The header and the controls are static, so they stay put while the
          list loads rather than being replaced by a placeholder of themselves.
          The panel below is equally static - loading, empty and populated all
          render inside the same frame. */}
      {filter === HIDDEN ? (
        <AgentsCard visible={null} total={total} controls={galleryControls}>
          <HiddenByYou resourceTypes={AGENT_TYPES} />
        </AgentsCard>
      ) : isLoading || (reviewing && suggestions.isLoading) ? (
        <AgentsCard visible={null} total={0} controls={galleryControls}>
          <CatalogLoading kind="agent" />
        </AgentsCard>
      ) : (error && agents.length === 0) || (reviewing && suggestions.error) ? (
        <AgentsCard visible={null} total={total} controls={galleryControls}>
          <ErrorState
            description={getErrorMessage(error ?? suggestions.error, tErrors)}
            cta={{
              label: tc("retry"),
              onClick: () => {
                void refetch();
                if (reviewing) suggestions.refetch();
              },
            }}
          />
        </AgentsCard>
      ) : (
        <AgentsCard visible={visible.length} total={total} controls={galleryControls}>
          {visible.length === 0 ? (
            <ListCardEmpty
              onClearFilters={filtersActive ? clearFilters : undefined}
              icon={Bot}
              title={
                nothingToReview
                  ? t("nothingToReview")
                  : filtersActive
                    ? t("nothingMatches")
                    : t("noAgentsYet")
              }
              description={
                nothingToReview
                  ? t("nothingToReviewDescription")
                  : filtersActive
                    ? t("noAgentHereMatches")
                    : canCreate
                      ? !ceilingKnown
                        ? undefined
                        : atLimit
                          ? tLimit("emptyGallery")
                          : t("createOneGiveInstructions")
                      : t("nobodyHasSharedAgent")
              }
              cta={
                filtersActive
                  ? {
                      label: t("clearFilters"),
                      onClick: clearFilters,
                    }
                  : canCreate && ceilingKnown && !atLimit
                    ? {
                        repeatsPageCreate: true,
                        label: (
                          <>
                            <Plus className="h-3.5 w-3.5" />
                            {t("newAgent")}
                          </>
                        ),
                        onClick: () => setCreateOpen(true),
                      }
                    : undefined
              }
            />
          ) : (
            <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {visible.map((agent) => {
                const finding = agent.can_edit ? findingOf(agent) : undefined;
                return (
                  <AgentCard
                    key={agent.id}
                    agent={agent}
                    canCreate={canCreate}
                    attention={attention.get(agent.id)}
                    busy={busyId === agent.id}
                    review={finding && { finding, actions: reviewActions(agent, finding) }}
                    actions={{
                      onDuplicate: () =>
                        clone.mutate(agent.id, {
                          onSuccess: (created) => router.push(ROUTES.AGENT_DETAIL(created.id)),
                        }),
                      onArchive: () => setPendingArchive(agent),
                      onRestore: () => unarchive.mutate(agent.id),
                      onDelete: () => setPendingDelete({ agent, draftOnly: false }),
                    }}
                  />
                );
              })}
            </div>
          )}
        </AgentsCard>
      )}

      <AgentTemplateDialog open={templatesOpen} onOpenChange={setTemplatesOpen} ceiling={ceiling} />
      <CreateAgentDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={(agent) => router.push(ROUTES.AGENT_DETAIL(agent.id))}
      />
      {importOpen && <ImportAgentDialog open onOpenChange={setImportOpen} />}

      {pendingArchive && (
        <ArchiveAgentDialog agent={pendingArchive} onClose={() => setPendingArchive(null)} />
      )}

      {pendingDelete && (
        <DeleteAgentDialog
          agent={pendingDelete.agent}
          draftOnly={pendingDelete.draftOnly}
          onClose={() => setPendingDelete(null)}
        />
      )}
    </div>
  );
}
