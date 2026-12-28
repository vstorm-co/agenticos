"use client";

import { FILTER_CONTROL } from "@/components/ui/control-styles";

import { useState } from "react";
import type { ReactNode } from "react";
import { BookOpen, ChevronDown, Library, ListFilter, Lock, Plus } from "lucide-react";

import { ListFilters } from "@/components/ui/list-filters";
import { PageHeader } from "@/components/dashboard/page-header";
import { ProposedChanges } from "@/components/skills/proposed-changes";
import { BrandIcon } from "@/components/icons/brand-icon";
import { ImportGitHubDialog } from "@/components/skills/import-github-dialog";
import { ImportSkillPackageDialog } from "@/components/skills/import-skill-package-dialog";
import { CreateSkillDialog } from "@/components/skills/create-skill-dialog";
import { SkillGalleryDialog } from "@/components/skills/skill-gallery-dialog";
import { SkillDetailDialog } from "@/components/skills/skill-detail-dialog";
import { ArrangeMenu, parseArrangement } from "@/components/skills/arrange-menu";
import { SkillGrid } from "@/components/skills/skill-grid";
import { SkillSections } from "@/components/skills/skill-sections";
import { SkillsReview, useSkillsReview } from "@/components/skills/skills-review";
import { HIDDEN, HiddenByYou, HousekeepingBanner, ReviewFilter } from "@/components/housekeeping";
import { categoryLabel } from "@/components/skills/category-input";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { EmptyState, ErrorState } from "@/components/states";
import {
  Button,
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { GroupFilter, NothingSharedWithGroup } from "@/components/groups/group-filter";
import { usePermissions, useSkillSections, useSkills, useUrlState } from "@/hooks";
import { useUrlOverlay } from "@/hooks/use-url-state";
import type { SkillSort } from "@/hooks/use-skills";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";

/**
 * One pressed-or-not control, used for the sort.
 *
 * The category filter used to share this shape, but it grew into a
 * multi-select menu; the sort stays a two-chip row because "pick one of two"
 * is exactly what a chip says.
 */
function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "touch:min-h-10 touch-manipulation rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
        // Ink for the chosen chip, same register as the primary button - the
        // accent stays out of filter chrome.
        active
          ? "bg-primary text-primary-foreground border-transparent"
          : "text-muted-foreground hover:bg-accent hover:text-foreground border-border",
      )}
    >
      {children}
    </button>
  );
}

const SKILL_REVIEW_TYPES = ["skill", "skill_fork"] as const;

export default function SkillsPage() {
  const [selectedSkill, skillView] = useUrlOverlay("skill");
  const t = useTranslations("pages.skills");
  const tPackage = useTranslations("skills.package");
  const tGitHub = useTranslations("skills.github");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [sort, setSort] = useState<SkillSort>("name");
  const [page, setPage] = useState(0);
  // Debounced because the search is a request, not a filter: an organization's
  // skills are paged by the database, so the client never holds them all.
  const search = useDebounced(query);
  // In the address, so a group's skills are a link somebody can send.
  const [groupId, setGroupId] = useUrlState("group");
  const [arrangeParam, setArrangeParam] = useUrlState("arrange");
  // Archived skills are a flat list of their own: the sections arrange the ones in use.
  // What housekeeping suggests reviewing is read from its suggestions instead.
  // `?show=` as on every other tab; links made before still say `?view=`.
  const [showParam, setShowParam] = useUrlState("show");
  const [legacyView, setLegacyView] = useUrlState("view");
  const viewParam = showParam ?? legacyView;
  const showArchived = viewParam === "archived";
  const reviewing = viewParam === "review";
  const hiding = viewParam === HIDDEN;
  const review = useSkillsReview(search, reviewing);
  const arrange = parseArrangement(arrangeParam);
  const arranged = arrange !== "none" && !showArchived && !reviewing && !hiding;
  // Suggestions carry no group or category, so the review takes neither filter.
  const showView = (next: string | null) => {
    if (next === "review" || next === HIDDEN) {
      setGroupId(null);
      setSelectedCategories([]);
    }
    if (legacyView !== null) setLegacyView(null);
    setShowParam(next);
    setPage(0);
  };
  const flat = useSkills({
    search,
    categories: selectedCategories,
    sort,
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
    groupId,
    archived: showArchived,
    enabled: !arranged && !reviewing,
  });
  const sectioned = useSkillSections({
    arrange: arranged ? arrange : "agent",
    search,
    categories: selectedCategories,
    sort,
    groupId,
    enabled: arranged,
  });
  const { categories, isLoading, error, refetch } = arranged ? sectioned : flat;
  const total = arranged ? sectioned.total : flat.total;
  const skills = arranged ? sectioned.sections.flatMap((section) => section.items) : flat.skills;
  const { can, isLoading: isLoadingPermissions } = usePermissions();

  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [gitHubOpen, setGitHubOpen] = useState(false);
  const [galleryOpen, setGalleryOpen] = useState(false);
  const tGallery = useTranslations("skills.gallery");

  const canCreate = can(Perm.skillsCreate);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const isSearching = search.trim() !== "";
  const isFiltering = isSearching || selectedCategories.length > 0 || groupId !== null;

  function toggleCategory(entry: string) {
    setSelectedCategories((picked) =>
      picked.includes(entry) ? picked.filter((one) => one !== entry) : [...picked, entry],
    );
    setPage(0);
  }

  const isBusy = isLoading || isLoadingPermissions;

  const header = (
    <PageHeader
      title={t("skills2")}
      description={t("skillKnowHowWritten")}
      secondaryActions={
        canCreate ? (
          <>
            <Button variant="outline" data-tour="skills-import" onClick={() => setImportOpen(true)}>
              {tPackage("title")}
            </Button>
            <Button variant="outline" data-tour="skills-github" onClick={() => setGitHubOpen(true)}>
              <BrandIcon name="github" mono className="h-4 w-4" />
              {tGitHub("import")}
            </Button>
            <Button
              variant="outline"
              data-tour="skills-gallery"
              onClick={() => setGalleryOpen(true)}
            >
              <Library className="h-4 w-4" />
              {tGallery("browse")}
            </Button>
          </>
        ) : undefined
      }
      actions={
        canCreate ? (
          <Button data-phone-create data-tour="skills-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            <span className="max-md:sr-only">{t("newSkill")}</span>
          </Button>
        ) : undefined
      }
    />
  );

  // Only once permissions are known: "you cannot see these" is a verdict, and
  // showing it while the answer is still in flight accuses the reader of
  // something the server has not said yet.
  if (!isBusy && !can(Perm.skillsView)) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <EmptyState
          icon={Lock}
          title={t("youCannotSeeOrganization")}
          description={t("askAdministratorAccessSkills")}
        />
      </div>
    );
  }

  // Rendered even on an empty result, unlike the grid: a search or a chip that
  // matched nothing has to leave the reader something to clear.
  const controls = (
    <div data-phone-search className="flex min-w-0 flex-wrap items-center gap-2">
      <SearchInput
        value={query}
        onChange={(next) => {
          setQuery(next);
          setPage(0);
        }}
        placeholder={t("searchSkills")}
        className="min-w-0 flex-1 md:w-56 md:flex-none max-md:[&_input]:h-11"
      />
      <ListFilters
        compact
        mobilePopover
        active={
          reviewing || hiding
            ? 0
            : selectedCategories.length + Number(groupId !== null) + Number(sort !== "name")
        }
        phoneTour="skills-archived"
        desktopInline={{
          active: Number(arrange !== "none") + Number(reviewing || hiding || showArchived),
          controls: (
            <>
              <ReviewFilter
                value={reviewing || hiding ? viewParam : showArchived ? "archived" : "all"}
                onValueChange={(next) => showView(next === "all" ? null : next)}
                options={[
                  { value: "all", label: t("viewFilterAll") },
                  { value: "archived", label: t("viewFilterArchived") },
                ]}
                resourceTypes={SKILL_REVIEW_TYPES}
                hidden
                aria-label={t("viewFilterLabel")}
                data-tour="skills-archived"
              />
              <div className="contents max-md:flex max-md:flex-col max-md:gap-1">
                <span className="text-muted-foreground text-xs md:hidden" aria-hidden>
                  {t("arrangeBy")}
                </span>
                <ArrangeMenu
                  fullLabel
                  value={arrange}
                  onChange={(next) => {
                    setArrangeParam(next === "none" ? null : next);
                    setPage(0);
                  }}
                />
              </div>
            </>
          ),
        }}
      >
        <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
          {/* A menu of checkboxes rather than a chip row: shelves are
                  additive - "devops or data" is a sensible question - and a
                  row of twenty chips is a wall where a count is a summary.
                  It appears only once somebody has categorized something -
                  a filter over one shelf filters nothing. */}
          <div className="grid w-full grid-cols-1 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center max-sm:[&>button]:w-full max-sm:[&>button]:justify-between">
            {!reviewing && categories.length > 0 && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  {/* Drawn like every other filter in the console - the
                          agents' label filters and the selects beside them. */}
                  <Button variant="outline" className={FILTER_CONTROL}>
                    <ListFilter
                      className="size-3.5 shrink-0 opacity-70"
                      strokeWidth={1.75}
                      aria-hidden
                    />
                    {selectedCategories.length === 0
                      ? t("allCategories")
                      : selectedCategories.length === 1
                        ? categoryLabel(selectedCategories[0]!)
                        : t("categoryCount", { count: selectedCategories.length })}
                    <ChevronDown className="h-4 w-4 opacity-60" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  {categories.map((entry) => (
                    <DropdownMenuCheckboxItem
                      key={entry}
                      checked={selectedCategories.includes(entry)}
                      onCheckedChange={() => toggleCategory(entry)}
                      // Picking several is the point; the menu staying open
                      // is what makes it a multi-select rather than a detour.
                      onSelect={(event) => event.preventDefault()}
                    >
                      {categoryLabel(entry)}
                    </DropdownMenuCheckboxItem>
                  ))}
                  {selectedCategories.length > 0 && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        onSelect={() => {
                          setSelectedCategories([]);
                          setPage(0);
                        }}
                      >
                        {t("clearFilter")}
                      </DropdownMenuItem>
                    </>
                  )}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
            {!reviewing && (
              <GroupFilter
                value={groupId}
                onChange={(next) => {
                  setGroupId(next);
                  setPage(0);
                }}
              />
            )}
          </div>
          {!reviewing && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-muted-foreground text-xs">{t("sort")}</span>
              <Chip
                active={sort === "name"}
                onClick={() => {
                  setSort("name");
                  setPage(0);
                }}
              >
                {t("name")}
              </Chip>
              <Chip
                active={sort === "updated"}
                onClick={() => {
                  setSort("updated");
                  setPage(0);
                }}
              >
                {t("recentlyUpdated")}
              </Chip>
            </div>
          )}
        </div>
      </ListFilters>
    </div>
  );

  return (
    <div className="flex flex-1 flex-col space-y-4">
      {header}

      {/* Above the list, because it is a decision somebody has to make and the
          list is a thing to browse. Absent entirely when nothing is waiting. */}
      <ProposedChanges />

      <HousekeepingBanner
        list="skills"
        resourceTypes={SKILL_REVIEW_TYPES}
        onReview={() => showView("review")}
      />

      <ListCard
        layout="grid"
        fill
        data-tour="skills-list"
        namedByPage
        title={t("skills")}
        // The count is a claim about the organization, and a failed request has
        // made none - so an error draws the skeleton, not "0 skills".
        counted={
          hiding
            ? null
            : reviewing
              ? review.reading || review.error
                ? null
                : t("skillCount", { count: review.cards.length })
              : isBusy || error
                ? null
                : t("skillCount", { count: total })
        }
        controls={controls}
      >
        <div className="space-y-4">
          {hiding ? (
            <HiddenByYou resourceTypes={SKILL_REVIEW_TYPES} />
          ) : reviewing ? (
            <SkillsReview review={review} search={search} onOpen={skillView.open} />
          ) : isBusy ? (
            <CatalogLoading kind="document" />
          ) : error ? (
            // Not the empty state: "no skills yet" and "the request failed" are
            // different facts, and only one of them offers a create button.
            <ErrorState
              description={getErrorMessage(error, tErrors)}
              cta={{ label: tc("retry"), onClick: () => void refetch() }}
            />
          ) : skills.length === 0 &&
            groupId !== null &&
            !isSearching &&
            selectedCategories.length === 0 ? (
            <NothingSharedWithGroup groupId={groupId} />
          ) : skills.length === 0 ? (
            <ListCardEmpty
              onClearFilters={
                isFiltering
                  ? () => {
                      setQuery("");
                      setSelectedCategories([]);
                      setGroupId(null);
                      setPage(0);
                    }
                  : undefined
              }
              icon={BookOpen}
              title={
                showArchived
                  ? t("noArchivedSkills")
                  : isFiltering
                    ? t("noSkillMatches")
                    : t("noSkillsYet")
              }
              description={
                showArchived
                  ? undefined
                  : isFiltering
                    ? t("namesDescriptionsPickedCategories")
                    : canCreate
                      ? t("writeDownSomethingYour")
                      : t("nobodyHasWrittenSkill")
              }
              cta={
                canCreate && !isFiltering && !showArchived
                  ? {
                      repeatsPageCreate: true,
                      label: (
                        <>
                          <Plus className="h-3.5 w-3.5" />
                          {t("newSkill2")}
                        </>
                      ),
                      onClick: () => setCreateOpen(true),
                    }
                  : undefined
              }
            />
          ) : arranged ? (
            <SkillSections
              sections={sectioned.sections}
              filters={{ search, categories: selectedCategories, sort, groupId }}
              onOpen={skillView.open}
            />
          ) : (
            <>
              <SkillGrid skills={skills} onOpen={skillView.open} />
              <Pager
                page={page}
                pageCount={pageCount}
                matched={total}
                total={total}
                onPage={setPage}
                counted={t("skillCount", { count: total })}
              />
            </>
          )}
        </div>
      </ListCard>

      {selectedSkill !== null && (
        <SkillDetailDialog
          id={selectedSkill}
          name={skills.find((skill) => skill.id === selectedSkill)?.name}
          canEdit={skills.find((skill) => skill.id === selectedSkill)?.can_edit}
          onClose={skillView.close}
        />
      )}
      <ImportSkillPackageDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        onImported={skillView.open}
      />
      <ImportGitHubDialog
        open={gitHubOpen}
        onOpenChange={setGitHubOpen}
        onImported={skillView.open}
      />
      <CreateSkillDialog open={createOpen} onOpenChange={setCreateOpen} />
      <SkillGalleryDialog open={galleryOpen} onOpenChange={setGalleryOpen} />
    </div>
  );
}
