"use client";

import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { Lock } from "lucide-react";
import { AppIcon as PanelsTopLeft } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { CreateApp } from "@/components/artifacts/create-app";
import { AgentFilter } from "@/components/artifacts/agent-filter";
import {
  ArchiveArtifactDialog,
  DeleteArtifactDialog,
} from "@/components/artifacts/artifact-archive";
import { ArtifactCard } from "@/components/artifacts/artifact-card";
import { PageHeader } from "@/components/dashboard/page-header";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { EmptyState, ErrorState } from "@/components/states";
import {
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  useDebounced,
} from "@/components/ui";
import { GroupFilter, NothingSharedWithGroup } from "@/components/groups/group-filter";
import { ListFilters } from "@/components/ui/list-filters";
import { usePermissions, useUrlState } from "@/hooks";
import { useArtifactAgents, useArtifactListActions, useArtifacts } from "@/hooks/use-artifacts";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { Artifact } from "@/types/artifact";
import { Perm } from "@/types/permissions";

type Shown = "live" | "all";
const SHOWN: readonly Shown[] = ["live", "all"];

/**
 * The pages agents published that the caller may open.
 *
 * No create control: an artifact is written by an agent's run, through the
 * Artifacts capability, so the empty state says where one comes from instead.
 */
export default function ArtifactsPage() {
  const t = useTranslations("artifacts");
  const router = useRouter();
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  const [agentId, setAgentId] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const search = useDebounced(query);
  // Kept in the URL like the tables list's, so a link can open the archive.
  const [shownParam, setShownParam] = useUrlState("show");
  const shown: Shown = shownParam === "all" ? "all" : "live";
  // In the address, so a group's apps are a link somebody can send.
  const [groupId, setGroupId] = useUrlState("group");
  const { artifacts, total, isLoading, error, refetch } = useArtifacts({
    search,
    agentId,
    includeArchived: shown === "all",
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
    groupId,
  });
  const { can, isLoading: isLoadingPermissions } = usePermissions();
  const { agents, isLoading: agentsLoading } = useArtifactAgents(
    !isLoadingPermissions && can(Perm.artifactsView),
  );
  // The role's edit right, as the agents and workflows lists gate their menus:
  // the server still decides each page, and refuses one the caller may not change.
  const canEdit = can(Perm.artifactsEdit);
  const { archive, unarchive, remove } = useArtifactListActions();
  const [pendingArchive, setPendingArchive] = useState<Artifact | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Artifact | null>(null);
  const busyId = archive.isPending
    ? archive.variables
    : unarchive.isPending
      ? unarchive.variables
      : remove.isPending
        ? remove.variables
        : undefined;
  const isFiltering =
    search.trim() !== "" || agentId !== null || groupId !== null || shown === "all";
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      actions={can(Perm.artifactsCreate) ? <CreateApp /> : undefined}
    />
  );

  if (!isLoadingPermissions && !can(Perm.artifactsView)) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <EmptyState icon={Lock} title={t("cannotSee")} description={t("askForAccess")} />
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col space-y-4">
      {header}
      <ListCard
        fill
        data-tour="artifacts-list"
        namedByPage
        layout="grid"
        title={t("title")}
        counted={error || isLoading ? null : t("count", { count: total })}
        // Which pages to show is always offered: when every page is archived the
        // live list is empty, and this is the one way to reach them.
        controls={
          <div
            data-phone-search={isFiltering || total > 0 || undefined}
            className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
          >
            {(isFiltering || total > 0) && (
              <SearchInput
                value={query}
                onChange={(next) => {
                  setQuery(next);
                  setPage(0);
                }}
                placeholder={t("search")}
                className="min-w-0 flex-1 md:w-56 md:flex-none max-md:[&_input]:h-11"
              />
            )}
            {/* Group, agent and archived behind one control, as on the other
                catalogs: three selects in a row wrapped to three lines on a phone. */}
            <ListFilters
              compact={isFiltering || total > 0}
              mobilePopover
              active={Number(groupId !== null) + Number(agentId !== null) + Number(shown === "all")}
            >
              {(isFiltering || total > 0) && (
                <>
                  <GroupFilter
                    value={groupId}
                    onChange={(next) => {
                      setGroupId(next);
                      setPage(0);
                    }}
                  />
                  <AgentFilter
                    agents={agents}
                    loading={agentsLoading}
                    value={agentId}
                    onChange={(next) => {
                      setAgentId(next);
                      setPage(0);
                    }}
                  />
                </>
              )}
              <Select
                value={shown}
                onValueChange={(value) => {
                  setShownParam(value === "all" ? "all" : null);
                  setPage(0);
                }}
              >
                <SelectTrigger size="sm" className="w-44" aria-label={t("shownFilter")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SHOWN.map((value) => (
                    <SelectItem key={value} value={value}>
                      {t(`shown.${value}`)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </ListFilters>
          </div>
        }
      >
        {isLoading || isLoadingPermissions ? (
          <CatalogLoading kind="document" />
        ) : error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : artifacts.length === 0 &&
          groupId !== null &&
          search.trim() === "" &&
          agentId === null ? (
          <NothingSharedWithGroup groupId={groupId} />
        ) : artifacts.length === 0 ? (
          <ListCardEmpty
            onClearFilters={
              isFiltering
                ? () => {
                    setQuery("");
                    setAgentId(null);
                    setGroupId(null);
                    setShownParam(null);
                    setPage(0);
                  }
                : undefined
            }
            icon={PanelsTopLeft}
            title={isFiltering ? t("noMatches") : t("noneYet")}
            description={isFiltering ? t("noMatchesWhy") : t("noneYetWhy")}
            // Somebody with no apps yet is one agent away from one (#2075).
            cta={
              isFiltering
                ? undefined
                : { label: t("noneYetCta"), onClick: () => router.push(ROUTES.AGENTS) }
            }
          />
        ) : (
          <div className="space-y-4">
            <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {artifacts.map((artifact) => (
                <ArtifactCard
                  key={artifact.id}
                  artifact={artifact}
                  busy={busyId === artifact.id}
                  actions={
                    canEdit
                      ? {
                          onArchive: () => setPendingArchive(artifact),
                          onRestore: () => unarchive.mutate(artifact.id),
                          onDelete: () => setPendingDelete(artifact),
                        }
                      : undefined
                  }
                />
              ))}
            </div>
            <Pager
              page={page}
              pageCount={Math.max(1, Math.ceil(total / PAGE_SIZE))}
              matched={total}
              total={total}
              onPage={setPage}
              counted={t("count", { count: total })}
            />
          </div>
        )}
      </ListCard>

      {pendingArchive && (
        <ArchiveArtifactDialog
          open
          onOpenChange={() => setPendingArchive(null)}
          title={pendingArchive.title}
          loading={archive.isPending}
          onConfirm={() =>
            archive.mutate(pendingArchive.id, { onSuccess: () => setPendingArchive(null) })
          }
        />
      )}
      {pendingDelete && (
        <DeleteArtifactDialog
          open
          onOpenChange={() => setPendingDelete(null)}
          title={pendingDelete.title}
          loading={remove.isPending}
          onConfirm={() =>
            remove.mutate(pendingDelete.id, { onSuccess: () => setPendingDelete(null) })
          }
        />
      )}
    </div>
  );
}
