"use client";

import { useListSize } from "@/hooks/use-list-size";
import { useState } from "react";
import { ImportResourceDialog } from "@/components/portability/resource-import-dialog";
import { Upload, Lock, Plus } from "lucide-react";
import { ProjectIcon as FolderKanban } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { CreateProjectDialog } from "@/components/projects/create-project-dialog";
import { ProjectCard } from "@/components/projects/project-card";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { ErrorState } from "@/components/states";
import {
  Button,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { usePermissions, useUrlState } from "@/hooks";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { Perm } from "@/types/permissions";

/**
 * Projects: instructions and files shared by every chat started in them.
 *
 * A grid of cards, the same shape as skills and context, because a project is a
 * thing somebody returns to rather than a row in a table.
 */
export default function ProjectsPage() {
  const t = useTranslations("projects");
  const tp = useTranslations("portability");
  const [importOpen, setImportOpen] = useState(false);
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const search = useDebounced(query);
  // In the address, so the sidebar's "+" opens the form from any page.
  const [asked, setAsked] = useUrlState("new");
  const createOpen = asked !== null;
  const setCreateOpen = (open: boolean) => setAsked(open ? "1" : null);
  const { projects, total, isLoading, error, refetch } = useProjects({
    search,
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const { can, isLoading: isLoadingPermissions } = usePermissions();
  const canCreate = can(Perm.projectsCreate);
  const isSearching = search.trim() !== "";
  useListSize("project", isLoading || error || isSearching ? undefined : total);

  const header = (
    <PageHeader
      title={t("title")}
      description={t("pageDescription")}
      secondaryActions={
        canCreate ? (
          <Button data-tour="projects-import" variant="outline" onClick={() => setImportOpen(true)}>
            <Upload className="size-4" />
            {tp("importProjectTitle")}
          </Button>
        ) : undefined
      }
      actions={
        canCreate ? (
          <Button data-phone-create data-tour="projects-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            <span className="max-md:sr-only">{t("newProject")}</span>
          </Button>
        ) : undefined
      }
    />
  );

  if (!isLoadingPermissions && !can(Perm.projectsView)) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <ListCard namedByPage fill empty title={t("title")}>
          <ListCardEmpty icon={Lock} title={t("cannotSee")} description={t("askForAccess")} />
        </ListCard>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col space-y-4">
      {header}
      {importOpen && (
        <ImportResourceDialog open={importOpen} onOpenChange={setImportOpen} rootKind="project" />
      )}
      <ListCard
        layout="grid"
        fill
        data-tour="projects-list"
        namedByPage
        title={t("title")}
        empty={!isLoading && !error && !isSearching && total === 0}
        controls={
          isLoading || isSearching || total > 0 ? (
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
          <CatalogLoading kind="project" />
        ) : error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : projects.length === 0 ? (
          <ListCardEmpty
            onClearFilters={
              isSearching
                ? () => {
                    setQuery("");
                    setPage(0);
                  }
                : undefined
            }
            icon={FolderKanban}
            title={isSearching ? t("noMatches") : t("noProjectsYet")}
            description={isSearching ? t("searchedNames") : t("noProjectsHint")}
          />
        ) : (
          <>
            <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {projects.map((project) => (
                <ProjectCard key={project.id} project={project} />
              ))}
            </div>
            <Pager
              page={page}
              pageCount={Math.max(1, Math.ceil(total / PAGE_SIZE))}
              matched={total}
              total={total}
              onPage={setPage}
              counted={t("projectCount", { count: total })}
            />
          </>
        )}
      </ListCard>

      <CreateProjectDialog
        open={createOpen && canCreate}
        onOpenChange={setCreateOpen}
        onCreated={(project) => {
          setCreateOpen(false);
          router.push(ROUTES.PROJECT_DETAIL(project.id));
        }}
      />
    </div>
  );
}
