"use client";

import { UsedBy } from "@/components/agents/used-by";
import { AudienceChip } from "@/components/sharing/audience-chip";
import { useEffect, useState } from "react";
import Link from "next/link";
import { ArchiveRestore, ArrowUpRight, Database, Plus, Sparkles, Search, Plug } from "lucide-react";

import { CreateKBDialog, KnowledgeIntegrations } from "@/components/kb";
import {
  FindingActions,
  FindingSlot,
  HousekeepingBanner,
  PlannedActionBadge,
} from "@/components/housekeeping";
import { SearchTab } from "@/components/rag/search-tab";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState } from "@/components/states";
import {
  Badge,
  ResourceCard,
  ResourceCardHeader,
  ResourceCardDescription,
  ResourceCardFooter,
  Button,
  ListCard,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { AddToAgent } from "@/components/agents/add-to-agent";
import { GroupFilter, NothingSharedWithGroup } from "@/components/groups/group-filter";
import { useGroups, useKnowledgeBases, usePermissions, useUrlState } from "@/hooks";
import { useOrgStore } from "@/stores";
import { ROUTES } from "@/lib/constants";
import type { KnowledgeBase } from "@/types";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";
import { notArchived } from "@/lib/knowledge-bases";
import { useKBArchive, useKBCanRestore } from "@/hooks/use-kb-archive";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import {
  useHousekeepingFindings,
  usePlannedPauses,
  useRowFindings,
} from "@/hooks/use-housekeeping-findings";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";

type RagTab = "bases" | "search" | "integrations";
type View = "all" | "archived" | "review";

const KB_TYPES = ["knowledge_base"] as const;

export default function RAGPage() {
  const t = useTranslations("pages.kb");
  const { kbs, isLoading, listError, fetchKBs } = useKnowledgeBases();
  const [createOpen, setCreateOpen] = useState(false);
  // Presentation, never enforcement - the server refuses regardless. A Viewer
  // holds `collections:view` only, and offering them a create button is
  // telling them to try something that cannot work.
  const { can } = usePermissions();
  const mayEdit = can(Perm.collectionsEdit);

  // The tab belongs in the URL, so a search is a link somebody can send - and
  // through `useUrlState` rather than reading `window` in a `useState`
  // initializer, which renders one value on the server and another in the
  // browser and costs a hydration mismatch: the bases flash before the named tab
  // appears.
  const [tabParam, setTabParam] = useUrlState("tab");
  const tab: RagTab = tabParam === "search" || tabParam === "integrations" ? tabParam : "bases";
  const setTab = (next: RagTab) => setTabParam(next === "bases" ? null : next);

  useEffect(() => {
    fetchKBs();
  }, [fetchKBs]);

  // Archived bases are a filter of their own: nothing searches them, nothing
  // can be added to them, and they do not count as stored here.
  const [viewParam, setViewParam] = useUrlState("view");
  const [showParam, setShowParam] = useUrlState("show");
  const view: View =
    showParam === "review" ? "review" : viewParam === "archived" ? "archived" : "all";
  const setView = (next: View) => {
    setShowParam(next === "review" ? next : null);
    setViewParam(next === "archived" ? next : null);
  };
  const suggestions = useHousekeepingFindings(KB_TYPES);
  const findingFor = useRowFindings(KB_TYPES);
  const findingOf = (kb: KnowledgeBase) =>
    findingFor("knowledge_base", { id: kb.id, is_active: true, archived_at: kb.archived_at });
  const reviewing = view === "review";
  const live = kbs.filter(notArchived);
  // All keeps an archived base that a suggestion names, so the banner never counts
  // a base that All hides.
  const listed =
    view === "archived"
      ? kbs.filter((kb) => !notArchived(kb))
      : reviewing
        ? kbs.filter((kb) => findingOf(kb) !== undefined)
        : kbs.filter((kb) => notArchived(kb) || findingOf(kb) !== undefined);

  // Default KB first, then newest first.
  const byDefaultThenNewest = (a: KnowledgeBase, b: KnowledgeBase) => {
    if (a.is_default !== b.is_default) return a.is_default ? -1 : 1;
    return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
  };
  const sorted = [...listed].sort(byDefaultThenNewest);
  const searchable = [...live].sort(byDefaultThenNewest);

  // The whole list arrives at once, so a group is a filter here rather than a
  // query - group names are unique in an organization, and the cards carry
  // them. The search tab still searches every base.
  const [groupId, setGroupId] = useUrlState("group");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { groups } = useGroups(orgId);
  const groupName = groups.find((entry) => entry.id === groupId)?.name;
  const shown =
    groupId === null
      ? sorted
      : sorted.filter((kb) => groupName !== undefined && kb.shared_groups?.includes(groupName));

  const loading = (isLoading && kbs.length === 0) || (reviewing && suggestions.isLoading);
  const failed = listError || (reviewing && suggestions.error !== null);

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("knowledgeBases")}
        description={t("groupRelatedDocumentsInto")}
        actions={
          mayEdit ? (
            <Button data-tour="knowledge-new" onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" />
              {/* The long label wrapped below the title on a phone. */}
              <span className="max-sm:sr-only">{t("newKnowledgeBase")}</span>
            </Button>
          ) : undefined
        }
      />

      {/* The shared underline strip - this page's look, now the primitive's.

          The root wraps the panels as well as the list: a trigger points at its
          panel with `aria-controls`, so a root closing after the list left those
          references dangling and the visible section with no `role="tabpanel"`.
          Pre-existing here; found reviewing the same change on the detail page. */}
      <Tabs
        className="flex flex-1 flex-col"
        value={tab}
        onValueChange={(next) => setTab(next as RagTab)}
      >
        <div className="flex min-w-0 items-center gap-3">
          <TabsList
            className="min-w-0 flex-1 max-md:grid max-md:grid-cols-3 max-md:gap-0 max-md:[&_svg]:hidden max-md:[&>button]:min-w-0 max-md:[&>button]:px-1.5 max-md:[&>button]:leading-tight max-md:[&>button]:whitespace-normal"
            data-tour="knowledge-tabs"
          >
            <TabsTrigger value="bases">
              <Database className="size-4 shrink-0" aria-hidden />
              {t("knowledgeBases")}
            </TabsTrigger>
            <TabsTrigger value="search">
              <Search className="size-4 shrink-0" aria-hidden />
              {t("search")}
            </TabsTrigger>
            {/* A page-level concern, so a tab beside the other two rather than a
              section below a grid three rows deep - and reachable without first
              choosing Knowledge bases (#939). */}
            <TabsTrigger value="integrations" data-tour="knowledge-tab-integrations">
              <Plug className="size-4 shrink-0" aria-hidden />
              {t("integrations")}
            </TabsTrigger>
          </TabsList>
        </div>

        {/* The scope selector is built from the base list, so a failed list is a
            failed search tab: handing it an empty array would have it say there
            is nothing to search, which is the list's own error wearing a fact's
            face. */}
        <TabsContent value="search" className="flex flex-1 flex-col">
          {listError ? (
            <ErrorState
              title={t("listFailedTitle")}
              description={t("listFailedDescription")}
              cta={{ label: t("retry"), onClick: () => fetchKBs() }}
            />
          ) : (
            <SearchTab
              kbs={searchable}
              loading={loading}
              onCreate={mayEdit ? () => setCreateOpen(true) : undefined}
            />
          )}
        </TabsContent>

        <TabsContent value="bases" className="flex-1 flex-col gap-4 data-[state=active]:flex">
          <HousekeepingBanner
            list="knowledge"
            resourceTypes={KB_TYPES}
            onReview={() => setView("review")}
          />
          <ListCard
            layout="grid"
            fill
            namedByPage
            title={t("bases")}
            empty={!loading && !listError && kbs.length === 0}
            controls={
              !listError && kbs.length > 0 ? (
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <Select value={view} onValueChange={(next) => setView(next as View)}>
                    <SelectTrigger
                      size="sm"
                      className="w-32"
                      aria-label={t("viewFilterLabel")}
                      data-tour="knowledge-archived"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">{t("viewFilterAll")}</SelectItem>
                      <SelectItem value="review">{t("viewFilterReview")}</SelectItem>
                      <SelectItem value="archived">{t("viewFilterArchived")}</SelectItem>
                    </SelectContent>
                  </Select>
                  {groups.length > 0 && <GroupFilter value={groupId} onChange={setGroupId} />}
                </div>
              ) : undefined
            }
          >
            {loading ? (
              // The same tiles the populated grid draws, as skeletons - a skeleton
              // that draws a different shape is a layout jump on every load.
              <div className="grid auto-rows-fr grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {[0, 1, 2].map((tile) => (
                  <ResourceCard
                    key={tile}
                    aria-hidden="true"
                    className="min-h-52 max-sm:min-h-0 max-sm:p-3.5"
                  >
                    <ResourceCardHeader>
                      <Skeleton className="size-10 shrink-0 rounded-xl" />
                      <div className="flex-1 space-y-2">
                        <Skeleton className="h-4 w-32" />
                        <Skeleton className="h-3 w-24" />
                      </div>
                    </ResourceCardHeader>
                    <div className="my-3 flex-1 space-y-2 sm:my-4">
                      <Skeleton className="h-3 w-full" />
                      <Skeleton className="h-3 w-4/5" />
                    </div>
                    <ResourceCardFooter>
                      <Skeleton className="h-3 w-24" />
                    </ResourceCardFooter>
                  </ResourceCard>
                ))}
              </div>
            ) : failed ? (
              // Not the empty state: "you have no bases" and "the request failed"
              // are different facts, and only one of them offers a create button.
              <ErrorState
                title={t("listFailedTitle")}
                description={t("listFailedDescription")}
                cta={{
                  label: t("retry"),
                  onClick: () => (listError ? fetchKBs() : suggestions.refetch()),
                }}
              />
            ) : groupId !== null && shown.length === 0 ? (
              <NothingSharedWithGroup groupId={groupId} />
            ) : kbs.length > 0 && shown.length === 0 ? (
              <ListCardEmpty
                icon={Database}
                title={t(
                  view === "archived"
                    ? "noArchivedBases"
                    : reviewing
                      ? "noBasesToReview"
                      : "everyBaseArchived",
                )}
              />
            ) : kbs.length === 0 ? (
              <ListCardEmpty
                icon={Database}
                title={t("noKnowledgeBasesYet")}
                description={mayEdit ? t("createOneGiveYour") : t("nothingHasBeenShared")}
                cta={
                  mayEdit
                    ? {
                        label: (
                          <>
                            <Plus className="h-3.5 w-3.5" />
                            {t("createKnowledgeBase")}
                          </>
                        ),
                        onClick: () => setCreateOpen(true),
                      }
                    : undefined
                }
              />
            ) : (
              <div className="rise-in grid auto-rows-fr grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {shown.map((kb) => (
                  <KBCard key={kb.id} kb={kb} finding={findingOf(kb)} />
                ))}
              </div>
            )}
          </ListCard>
        </TabsContent>

        {/* The thing the collections are fed from: a connector configured once
            and cloned into each base that needs it. `targets` is the base list,
            so this tab needs it loaded - which is why it is the same query
            rather than a second one. */}
        <TabsContent value="integrations" className="flex min-w-0 flex-1 flex-col gap-5">
          <div data-tour="knowledge-integrations" className="flex min-h-0 flex-1 flex-col">
            <KnowledgeIntegrations targets={live} />
          </div>
        </TabsContent>
      </Tabs>

      <CreateKBDialog open={createOpen} onOpenChange={setCreateOpen} onCreated={() => fetchKBs()} />
    </div>
  );
}

function KBCard({ kb, finding }: { kb: KnowledgeBase; finding?: HousekeepingFinding }) {
  const t = useTranslations("pages.kb");
  const th = useTranslations("housekeeping");
  const router = useRouter();
  const { can } = usePermissions();
  const archived = !notArchived(kb);
  const canAdd = can(Perm.agentsEdit) && !archived;
  const plannedPause = usePlannedPauses("knowledge_base")(kb.id);
  const pausing = plannedPause?.done_at === null ? plannedPause : undefined;

  // The class list below is a class list, not a message. It was in
  // `messages/en.json` as `groupBorderBorderBg2`, read through
  // `useTranslations` and handed to `cn()` - a translator opening `pl.json` was
  // being asked to translate Tailwind. Its leading `group` is gone with it: the
  // only `group-hover` in this file was on the delete button #303 removed, so
  // it named a relationship nothing was on the other end of.
  return (
    <ResourceCard className="min-h-52 max-sm:min-h-0 max-sm:p-3.5">
      {/* The card is a link and nothing else, so the layering is a link over
          content that declines the click rather than the three-way z-index
          argument this used to be. Deleting a collection now lives on the
          collection's own page, which is where you can see what it holds. */}
      <Link
        href={ROUTES.RAG_DETAIL(kb.id)}
        className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] focus-visible:ring-2 focus-visible:outline-none"
        aria-label={t("openCollection", { name: kb.name })}
      />

      <ResourceCardHeader className="pointer-events-none">
        <span className="bg-muted text-foreground grid size-10 shrink-0 place-items-center rounded-xl">
          <Database className="size-5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1 space-y-1.5">
          <h3 className="text-foreground line-clamp-2 font-semibold break-words">{kb.name}</h3>
          <div className="flex min-w-0 flex-wrap items-center gap-1.5">
            <AudienceChip visibility={kb.visibility ?? "private"} groups={kb.shared_groups} />
            {pausing && <PlannedActionBadge planned={pausing} />}
          </div>
          {finding && <FindingSlot finding={finding} />}
        </div>
      </ResourceCardHeader>
      {kb.description && (
        <ResourceCardDescription className="pointer-events-none my-3 line-clamp-2 sm:my-4">
          {kb.description}
        </ResourceCardDescription>
      )}
      <div className="pointer-events-none relative mt-auto">
        {(kb.used_by?.length ?? 0) > 0 && <UsedBy agents={kb.used_by} className="mt-2" />}

        <ResourceCardFooter className="text-muted-foreground mt-3 text-xs max-sm:pt-1.5">
          {kb.is_default && (
            <Badge variant="outline" className="font-normal">
              {t("default")}
            </Badge>
          )}
          {archived && (
            <Badge variant="secondary" className="font-normal">
              {t("archivedBadge")}
            </Badge>
          )}
          {/* The audience chip above already says personal or organization; only
              a deployment-wide collection has something to add. */}
          {kb.scope === "app" && (
            <span className="inline-flex items-center gap-1.5 truncate">
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{t("scopeApp")}</span>
            </span>
          )}
          <div className="ml-auto flex items-center gap-1">
            {finding && (
              <span className="pointer-events-auto relative z-10">
                <FindingActions
                  finding={finding}
                  plannedPause={pausing}
                  actions={[
                    {
                      key: "open",
                      label: th("actions.openToReview"),
                      onSelect: () => router.push(ROUTES.RAG_DETAIL(kb.id)),
                    },
                  ]}
                />
              </span>
            )}
            {/* Above the card's link, and in the arrow's place for whoever may give
                it to an agent - the next step after filling a base (#2075). */}
            {archived ? (
              <RestoreFromCard kbId={kb.id} />
            ) : canAdd ? (
              <AddToAgent
                resource={{ kind: "collection", id: kb.id }}
                name={kb.name}
                className="touch:min-h-11 pointer-events-auto relative z-10 h-8 text-[13px]"
              />
            ) : (
              <ArrowUpRight className="h-4 w-4 shrink-0" />
            )}
          </div>
        </ResourceCardFooter>
      </div>
    </ResourceCard>
  );
}

/**
 * Restore on an archived base's card, for whoever may write to that base: asked of
 * the base itself, since a grant can lift one base above what the role allows.
 */
function RestoreFromCard({ kbId }: { kbId: string }) {
  const t = useTranslations("pages.kb");
  const mayRestore = useKBCanRestore(kbId);
  const { restore } = useKBArchive();
  if (!mayRestore) return <ArrowUpRight className="h-4 w-4 shrink-0" />;
  return (
    <Button
      type="button"
      size="sm"
      variant="outline"
      disabled={restore.isPending}
      onClick={() => restore.mutate(kbId)}
      className="pointer-events-auto relative z-10 h-8 text-[13px]"
    >
      <ArchiveRestore className="h-3.5 w-3.5" />
      {t("restore")}
    </Button>
  );
}
