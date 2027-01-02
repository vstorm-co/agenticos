"use client";

import { useId, useState } from "react";
import Link from "next/link";
import {
  Bot,
  Check,
  Database,
  Layers,
  LayoutTemplate,
  Plus,
  Star,
  Unlink,
  Workflow,
} from "lucide-react";
import { useTranslations } from "next-intl";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  ListCard,
  ListCardEmpty,
  SearchInput,
  Tabs,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { ErrorState, LoadingState } from "@/components/states";
import { useProjectResources, useProjectResourceCandidates } from "@/hooks/use-project-resources";
import { usePermissions } from "@/hooks/use-permissions";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";
import type {
  ProjectResource,
  ProjectResourceKind,
  ProjectResourceRef,
  ResourceCandidate,
} from "@/lib/project-resources-api";
import type { Project } from "@/types/projects";
import { Perm } from "@/types/permissions";

const kinds = ["agent", "workflow", "app", "table"] as const;
const icons = { agent: Bot, workflow: Workflow, app: LayoutTemplate, table: Database };
const permissions = {
  agent: Perm.agentsView,
  workflow: Perm.workflowsView,
  app: Perm.artifactsView,
  table: Perm.tablesView,
};
const href = (item: ProjectResource) =>
  ({
    agent: ROUTES.AGENT_DETAIL,
    workflow: ROUTES.WORKFLOW_DETAIL,
    app: ROUTES.ARTIFACT_DETAIL,
    table: ROUTES.TABLE_DETAIL,
  })[item.kind](item.resource_id);

export function ProjectResources({ project }: { project: Project }) {
  const t = useTranslations("projects.resources");
  const errors = useTranslations("errors");
  const [search, setSearch] = useState("");
  const [adding, setAdding] = useState(false);
  const resources = useProjectResources(project.id, search);
  const failure =
    resources.error ?? resources.add.error ?? resources.remove.error ?? resources.entrypoint.error;
  const searching = search.trim() !== "";
  const nothingLinked = !resources.isLoading && !searching && resources.data?.items.length === 0;
  const add = project.can_edit ? () => setAdding(true) : undefined;
  return (
    // The same card as the Chats tab: search on the left, the one action on the
    // right. What a link keeps and what removing one does is said in the add
    // dialog, where it matters.
    <ListCard
      namedByPage
      fill
      title={t("title")}
      data-tour="project-resources"
      empty={nothingLinked}
      contentClassName="p-0"
      controls={
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder={t("search")}
          className="sm:w-64"
        />
      }
      action={
        add && (
          <Button onClick={add}>
            <Plus aria-hidden className="size-4" />
            {t("add")}
          </Button>
        )
      }
    >
      {failure && <ErrorState className="my-6" description={getErrorMessage(failure, errors)} />}
      {resources.isLoading ? (
        <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6" />
      ) : resources.data?.items.length === 0 ? (
        searching || !project.can_edit ? (
          <ListCardEmpty
            icon={Layers}
            title={t("empty")}
            onClearFilters={searching ? () => setSearch("") : undefined}
          />
        ) : (
          <Suggestions
            busy={resources.add.isPending}
            onAdd={(ref) => resources.add.mutate([ref])}
            onMore={() => setAdding(true)}
          />
        )
      ) : (
        <ul className="list-rows min-h-0 flex-1 overflow-y-auto">
          {resources.data?.items.map((item) => {
            return (
              <li
                key={`${item.kind}:${item.resource_id}`}
                className="list-row flex flex-wrap items-center gap-3 py-3"
              >
                <ResourceMark kind={item.kind} item={{ id: item.resource_id, ...item }} />
                <div className="min-w-0 flex-1">
                  <Link href={href(item)} className="hover:underline">
                    {item.name}
                  </Link>
                  <p className="text-muted-foreground text-sm">
                    {t(item.kind)}
                    {item.is_entrypoint && ` · ${t("main")}`}
                  </p>
                  {item.description && (
                    <p className="text-muted-foreground mt-1 line-clamp-2 text-sm">
                      {item.description}
                    </p>
                  )}
                </div>
                {project.can_edit && (
                  <div className="flex gap-1">
                    {item.kind === "workflow" && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={item.is_entrypoint ? t("unsetMain") : t("setMain")}
                        title={item.is_entrypoint ? t("unsetMain") : t("setMain")}
                        disabled={resources.entrypoint.isPending}
                        onClick={() =>
                          resources.entrypoint.mutate(item.is_entrypoint ? null : item.resource_id)
                        }
                      >
                        <Star aria-hidden className={item.is_entrypoint ? "fill-current" : ""} />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t("remove", { name: item.name })}
                      title={t("remove", { name: item.name })}
                      disabled={resources.remove.isPending}
                      onClick={() => resources.remove.mutate(item)}
                    >
                      <Unlink aria-hidden />
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {adding && <AddResources projectId={project.id} close={() => setAdding(false)} />}
    </ListCard>
  );
}

/** How many of a kind an empty project offers by name. */
const SUGGESTED = 4;

/** What this person could link right now, by name: an empty project starts with a choice. */
function Suggestions({
  busy,
  onAdd,
  onMore,
}: {
  busy: boolean;
  onAdd: (ref: ProjectResourceRef) => void;
  onMore: () => void;
}) {
  const t = useTranslations("projects.resources");
  const { can } = usePermissions();
  return (
    <div className="space-y-6 py-(--card-pad)">
      <p className="text-muted-foreground max-w-prose">{t("purpose")}</p>
      <div className="grid gap-x-10 gap-y-8 lg:grid-cols-2">
        {kinds
          .filter((kind) => can(permissions[kind]))
          .map((kind) => (
            <SuggestedKind key={kind} kind={kind} busy={busy} onAdd={onAdd} />
          ))}
      </div>
      <Button variant="outline" onClick={onMore}>
        {t("browse")}
      </Button>
    </div>
  );
}

function SuggestedKind({
  kind,
  busy,
  onAdd,
}: {
  kind: ProjectResourceKind;
  busy: boolean;
  onAdd: (ref: ProjectResourceRef) => void;
}) {
  const t = useTranslations("projects.resources");
  const candidates = useProjectResourceCandidates(kind, true);
  const heading = useId();
  if (!candidates.isLoading && !candidates.data?.length) return null;
  return (
    <section aria-labelledby={heading}>
      <h3 id={heading} className="mb-1 text-sm font-medium">
        {t(`kinds.${kind}`)}
      </h3>
      {candidates.isLoading ? (
        <LoadingState variant="skeleton-list" rows={3} />
      ) : (
        <ul className="divide-y">
          {candidates.data?.slice(0, SUGGESTED).map((item) => (
            <li key={item.id} className="flex min-h-16 items-center gap-3 py-2.5">
              <ResourceMark kind={kind} item={item} />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{item.name}</span>
                {item.description && (
                  <span className="text-muted-foreground line-clamp-1 text-sm">
                    {item.description}
                  </span>
                )}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={busy}
                aria-label={t("addNamed", { name: item.name })}
                onClick={() => onAdd({ kind, resource_id: item.id })}
              >
                <Plus aria-hidden />
                {t("addOne")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function AddResources({ projectId, close }: { projectId: string; close: () => void }) {
  const descriptionPrefix = useId();
  const t = useTranslations("projects.resources");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const { can } = usePermissions();
  const allowed = kinds.filter((kind) => can(permissions[kind]));
  const [chosenKind, setKind] = useState<ProjectResourceKind | null>(null);
  const kind = allowed.find((item) => item === chosenKind) ?? allowed[0] ?? "agent";
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const candidates = useProjectResourceCandidates(kind, allowed.includes(kind));
  const resources = useProjectResources(projectId);
  const linked = new Set(
    resources.data?.items.filter((item) => item.kind === kind).map((item) => item.resource_id),
  );
  const failure = resources.add.error ?? candidates.error;
  const filtered = (candidates.data ?? []).filter((item) =>
    `${item.name} ${item.description ?? ""}`
      .toLocaleLowerCase()
      .includes(search.toLocaleLowerCase()),
  );
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !resources.add.isPending) close();
      }}
    >
      <DialogContent
        dismissible={!resources.add.isPending}
        className={cn(DIALOG_FORM, DIALOG_COLUMN)}
      >
        <DialogHeader>
          <DialogTitle>{t("add")}</DialogTitle>
          <DialogDescription>{t("hint")}</DialogDescription>
        </DialogHeader>
        {/* The kinds as one row of tabs beside the search: a full-width
            dropdown over a short search box read as two forms. */}
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {allowed.length > 1 && (
            <Tabs
              className="max-w-full min-w-0 max-md:w-full"
              value={kind}
              onValueChange={(value) => {
                const next = kinds.find((item) => item === value);
                if (next) {
                  setKind(next);
                  setSelected([]);
                }
              }}
            >
              <TabsList
                aria-label={t("kind")}
                className="bg-foreground/[0.04] h-9 max-w-full gap-0.5 rounded-lg p-0.5 shadow-none"
              >
                {allowed.map((item) => {
                  const Icon = icons[item];
                  return (
                    <TabsTrigger
                      key={item}
                      value={item}
                      className="data-[state=active]:bg-card h-8 gap-2 rounded-md border-0 px-3 py-0 text-xs data-[state=active]:border-transparent data-[state=active]:shadow-sm"
                    >
                      <Icon aria-hidden className="size-3.5" />
                      {t(`kinds.${item}`)}
                    </TabsTrigger>
                  );
                })}
              </TabsList>
            </Tabs>
          )}
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder={t("search")}
            className="min-w-40 flex-1 max-md:basis-full"
          />
        </div>
        {failure && <ErrorState description={getErrorMessage(failure, errors)} />}
        {/* One height whatever a tab holds: a list sized to its rows moved the
            centred dialog each time the kind changed. */}
        <div
          data-resource-candidates
          className="-mx-2 h-[min(22rem,45dvh)] min-h-0 space-y-0.5 overflow-y-auto overscroll-contain px-2 md:shrink-0"
          aria-busy={candidates.isLoading}
        >
          {!candidates.isLoading && !failure && filtered.length === 0 && (
            <p className="text-muted-foreground py-8 text-center text-sm">{t("noMatches")}</p>
          )}
          {candidates.isLoading ? (
            <LoadingState variant="skeleton-list" rows={3} />
          ) : (
            filtered.map((item) => {
              const added = linked.has(item.id);
              return (
                <label
                  key={item.id}
                  className={cn(
                    "flex min-h-14 items-center gap-3 rounded-lg px-2 py-2",
                    added ? "cursor-default" : "hover:bg-muted cursor-pointer",
                  )}
                >
                  {added ? (
                    // Already in the project: a mark rather than a box nobody can untick.
                    <Check className="text-muted-foreground size-4 shrink-0" aria-hidden />
                  ) : (
                    <Checkbox
                      aria-label={item.name}
                      aria-describedby={`${descriptionPrefix}-${kind}-${item.id}`}
                      checked={selected.includes(item.id)}
                      disabled={
                        resources.add.isPending ||
                        (!selected.includes(item.id) && selected.length >= 100)
                      }
                      onCheckedChange={(checked) =>
                        setSelected((ids) =>
                          checked === true ? [...ids, item.id] : ids.filter((id) => id !== item.id),
                        )
                      }
                    />
                  )}
                  <ResourceMark kind={kind} item={item} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{item.name}</span>
                    <span
                      id={`${descriptionPrefix}-${kind}-${item.id}`}
                      title={item.description || t(kind)}
                      className="text-muted-foreground mt-0.5 line-clamp-1 text-xs"
                    >
                      {item.description || t(kind)}
                    </span>
                  </span>
                  {added && (
                    <span className="text-muted-foreground shrink-0 text-xs">{t("added")}</span>
                  )}
                </label>
              );
            })
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close} disabled={resources.add.isPending}>
            {common("cancel")}
          </Button>
          <Button
            disabled={!selected.length || resources.add.isPending}
            onClick={() =>
              resources.add.mutate(
                selected.map((resource_id) => ({ kind, resource_id })),
                { onSuccess: close },
              )
            }
          >
            {t("addSelected", { count: selected.length })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ResourceMark({ kind, item }: { kind: ProjectResourceKind; item?: ResourceCandidate }) {
  if (kind === "agent" && item?.slug)
    return (
      <AgentAvatar
        agentId={item.id}
        slug={item.slug}
        hasAvatar={item.has_avatar}
        colorSlot={item.avatar_color}
        size="md"
      />
    );
  if (kind === "workflow" || kind === "table")
    return <ResourceIcon kind={kind} className="size-9 [&_svg]:size-4" />;
  const Icon = icons[kind];
  return (
    <span
      className="bg-muted text-muted-foreground grid size-9 shrink-0 place-items-center rounded-xl"
      aria-hidden
    >
      <Icon className="size-4" />
    </span>
  );
}
