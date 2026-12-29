"use client";

import { use, useState } from "react";
import Link from "next/link";
import {
  AppWindow,
  BookOpen,
  Bot,
  Database,
  FileText,
  Pencil,
  Plug,
  Plus,
  Share2,
  Users,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentCard } from "@/components/agents/agent-card";
import { Skeleton } from "@/components/ui/skeleton";
import { TaskBoardButton } from "@/components/tasks/task-board-button";
import { PageHeader } from "@/components/dashboard/page-header";
import { AddToGroupDialog } from "@/components/groups/add-to-group-dialog";
import { DepartmentBudget } from "@/components/groups/department-budget";
import { DepartmentQuality } from "@/components/groups/department-quality";
import { GroupIcon } from "@/components/groups/group-icon";
import { GroupFormDialog } from "@/components/orgs/group-form-dialog";
import { GroupMembersDialog } from "@/components/orgs/group-members-dialog";
import { ErrorState } from "@/components/states";
import { Button, ListCardEmpty } from "@/components/ui";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import { useAgents, useGroupMembers, useGroupResources, useGroups, usePermissions } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useAuthStore, useOrgStore } from "@/stores";
import type { GroupResource } from "@/types/groups";
import { Perm } from "@/types/permissions";

interface PageProps {
  params: Promise<{ id: string }>;
}

/** How many of the group's people the header shows by face. */
const FACES = 4;

/** Each kind of thing a group can be given: its icon, its heading, and where it opens. */
const KINDS: readonly {
  kind: GroupResource["kind"];
  icon: typeof Bot;
  heading: string;
  href: (id: string) => string;
}[] = [
  { kind: "agent", icon: Bot, heading: "Agents", href: ROUTES.AGENT_DETAIL },
  { kind: "collection", icon: Database, heading: "Collections", href: ROUTES.RAG_DETAIL },
  { kind: "skill", icon: BookOpen, heading: "Skills", href: ROUTES.SKILL_DETAIL },
  { kind: "context", icon: FileText, heading: "Context", href: () => ROUTES.CONTEXT },
  { kind: "artifact", icon: AppWindow, heading: "Apps", href: ROUTES.ARTIFACT_DETAIL },
  { kind: "mcp_connection", icon: Plug, heading: "McpServers", href: () => ROUTES.MCP_SERVERS },
];

/**
 * One group - a department: who is in it and what it has been given (#2072).
 *
 * What it has been given is what was shared with it, narrowed by the server to
 * what the reader may open; a member of Sales reading Finance's page sees the
 * Finance things they could open anyway, and nothing else.
 */
export default function GroupPage({ params }: PageProps) {
  const t = useTranslations("groups");
  const tErrors = useTranslations("errors");
  const ts = useTranslations("states");
  const tc = useTranslations("common");
  const { id } = use(params);
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { can } = usePermissions();
  const canManage = can(Perm.membersManage);
  const {
    groups,
    isLoading: groupsLoading,
    error: groupError,
    refetch: refetchGroups,
  } = useGroups(orgId);
  const { resources, isLoading, error, refetch: refetchResources } = useGroupResources(orgId, id);
  const userId = useAuthStore((state) => state.user?.id);
  const { members: people } = useGroupMembers(orgId, id);
  // A lead reads their department's answer quality without `runs:view` (#2101).
  const leads = people.some((person) => person.user_id === userId && person.is_lead);
  const seesRuns = can(Perm.runsView);
  const [editing, setEditing] = useState(false);
  const [members, setMembers] = useState(false);
  const [adding, setAdding] = useState(false);
  const group = groups.find((entry) => entry.id === id);

  if (groupsLoading)
    return (
      <div className="space-y-6" role="status" aria-label={ts("loading")}>
        <div className="space-y-3">
          <Skeleton className="h-4 w-32" />
          <Skeleton className="h-9 w-64" />
        </div>
        {(seesRuns || leads) && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Skeleton className="h-64 w-full rounded-2xl" />
            <Skeleton className="h-64 w-full rounded-2xl" />
          </div>
        )}
        <ResourceSkeleton />
      </div>
    );
  if (groupError)
    return (
      <ErrorState
        description={getErrorMessage(groupError, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void refetchGroups() }}
      />
    );
  if (!group) {
    return <ErrorState title={t("groupNotFound")} description={t("groupNotFoundWhy")} />;
  }

  return (
    <div className="space-y-8">
      <PageHeader
        breadcrumbs={[{ label: t("departmentsTitle"), href: ROUTES.GROUPS }, { label: group.name }]}
        title={group.name}
        icon={<GroupIcon icon={group.icon} className="h-10 w-10 [&_svg]:h-5 [&_svg]:w-5" />}
        description={group.description ?? undefined}
        secondaryActions={
          <>
            <Button variant="outline" onClick={() => setMembers(true)} data-tour="group-members">
              {people.length > 0 ? (
                <span className="flex -space-x-1.5" aria-hidden>
                  {people.slice(0, FACES).map((person) => (
                    <EntityAvatar
                      key={person.user_id}
                      seed={person.user_id}
                      name={person.full_name || person.email}
                      imageSrc={`/api/users/avatar/${person.user_id}`}
                      size="xs"
                      className="ring-background ring-2"
                      ariaHidden
                    />
                  ))}
                </span>
              ) : (
                <Users className="h-4 w-4" />
              )}
              {t("memberCount", { count: group.member_count })}
            </Button>
            <TaskBoardButton fullLabel scope="group" scopeId={group.id} />
          </>
        }
        menu={[
          canManage && {
            kind: "item",
            label: t("editGroup"),
            icon: Pencil,
            onSelect: () => setEditing(true),
          },
        ]}
        actions={
          <Button
            onClick={() => setAdding(true)}
            data-tour="group-add-to"
            className={!isLoading && !error && resources.length === 0 ? "max-md:hidden" : undefined}
          >
            <Share2 className="h-4 w-4" />
            <span className="max-md:sr-only">{t("addToGroup")}</span>
          </Button>
        }
      />

      {error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={{ label: tc("retry"), onClick: () => void refetchResources() }}
        />
      ) : isLoading ? (
        <ResourceSkeleton />
      ) : resources.length === 0 ? (
        <ListCardEmpty
          icon={Users}
          title={t("nothingSharedYet", { name: group.name })}
          description={t("nothingSharedYetWhy")}
          cta={{ label: t("addToGroup"), onClick: () => setAdding(true) }}
        />
      ) : (
        <GroupResources resources={resources} onAdd={() => setAdding(true)} />
      )}

      {(seesRuns || leads) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {seesRuns && <DepartmentBudget orgId={orgId} group={group} />}
          <DepartmentQuality orgId={orgId} group={group} />
        </div>
      )}

      {editing && <GroupFormDialog orgId={orgId} group={group} onClose={() => setEditing(false)} />}
      {adding && <AddToGroupDialog orgId={orgId} group={group} onClose={() => setAdding(false)} />}
      {members && (
        <GroupMembersDialog
          orgId={orgId}
          group={group}
          canManage={canManage}
          onClose={() => setMembers(false)}
        />
      )}
    </div>
  );
}

/** What the group can use: its agents as the gallery draws them, then the rest by kind. */
function GroupResources({ resources, onAdd }: { resources: GroupResource[]; onAdd: () => void }) {
  const t = useTranslations("groups");
  const { agents } = useAgents();
  const byId = new Map(agents.map((agent) => [agent.id, agent]));
  const shared = resources.filter((resource) => resource.kind === "agent");
  const known = shared.flatMap((resource) => byId.get(resource.id) ?? []);
  // One the reader's own list does not carry (an archived one) is still named, below.
  const listed = resources.filter((item) => item.kind !== "agent" || !byId.has(item.id));
  return (
    <>
      <section className="space-y-4" aria-label={t("agentsFor")}>
        <h2 className="text-base font-semibold">{t("agentsFor")}</h2>
        <div className="grid gap-4 max-md:gap-2 md:grid-cols-2 xl:grid-cols-3">
          {known.map((agent) => (
            <AgentCard
              key={agent.id}
              agent={agent}
              start={
                agent.can_run && agent.status === "published"
                  ? { href: `${ROUTES.CHAT}?with=${agent.id}`, onAsk: () => undefined }
                  : undefined
              }
            />
          ))}
          <button
            type="button"
            onClick={onAdd}
            className="text-muted-foreground hover:text-foreground hover:border-foreground/40 focus-visible:ring-ring flex min-h-16 flex-col items-center justify-center gap-2 rounded-2xl border border-dashed p-5 text-center text-sm transition-colors outline-none focus-visible:ring-2 md:min-h-56"
          >
            <Plus className="size-5" aria-hidden />
            {t("addTile")}
          </button>
        </div>
      </section>
      {listed.length > 0 && (
        <div className="grid items-start gap-x-8 gap-y-6 md:grid-cols-2 xl:grid-cols-3">
          {KINDS.map(({ kind, icon: Icon, heading, href }) => {
            const items = listed.filter((resource) => resource.kind === kind);
            if (items.length === 0) return null;
            return (
              <section
                key={kind}
                className="min-w-0 space-y-2"
                aria-label={t(`resource${heading}`)}
              >
                <h2 className="text-base font-semibold">{t(`resource${heading}`)}</h2>
                <ul className="space-y-1">
                  {items.map((item) => (
                    <li key={item.id}>
                      <Link
                        href={href(item.id)}
                        className="hover:bg-accent/50 -mx-2 flex min-h-12 min-w-0 items-center gap-3 rounded-lg px-2 py-2"
                      >
                        <span className="bg-muted grid size-9 shrink-0 place-items-center rounded-lg">
                          <Icon className="text-muted-foreground size-4" aria-hidden />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm font-medium [overflow-wrap:anywhere]">
                            {item.name}
                          </span>
                          <span className="text-muted-foreground block text-xs">
                            {t(`level.${item.level}`)}
                          </span>
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}

function ResourceSkeleton() {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-hidden>
      {[0, 1, 2].map((card) => (
        <Skeleton key={card} className="h-56 w-full rounded-2xl max-md:h-16" />
      ))}
    </div>
  );
}
