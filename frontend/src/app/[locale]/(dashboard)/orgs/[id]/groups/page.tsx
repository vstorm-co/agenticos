"use client";

import { use, useState } from "react";
import { Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { GroupFormDialog } from "@/components/orgs/group-form-dialog";
import { GroupList } from "@/components/orgs/group-list";
import { GroupMembersDialog } from "@/components/orgs/group-members-dialog";
import { Button, ConfirmDialog } from "@/components/ui";
import { useGroups, usePermissions } from "@/hooks";
import { useTenantId } from "@/hooks/use-organizations";
import { Perm } from "@/types/permissions";
import type { Group } from "@/types/groups";

interface PageProps {
  params: Promise<{ id: string }>;
}

/**
 * An organization's groups: named sets of its members, shared with as one.
 *
 * The member directory permission covers groups as well. Changes to group
 * definitions require member management.
 */
export default function GroupsPage({ params }: PageProps) {
  const t = useTranslations("groups");
  const { id: orgId } = use(params);
  const access = usePermissions();
  const canView = useTenantId() === orgId && access.isLoaded && access.can(Perm.membersView);
  const canManage = canView && access.can(Perm.membersManage);
  const { groups, isLoading, error, remove, refetch } = useGroups(canView ? orgId : "");
  // `"new"` for the create dialog, a group for the edit one.
  const [editing, setEditing] = useState<Group | "new" | null>(null);
  const [deleting, setDeleting] = useState<Group | null>(null);
  const [viewing, setViewing] = useState<Group | null>(null);

  const confirmDelete = (group: Group) => {
    remove.mutate(group.id, { onSuccess: () => setDeleting(null) });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <GroupList
        action={
          canManage && (
            <Button data-phone-create onClick={() => setEditing("new")} data-tour="org-groups-new">
              <Plus aria-hidden />
              <span className="max-md:sr-only">{t("newGroup")}</span>
            </Button>
          )
        }
        groups={groups}
        onRetry={() => void (access.error ? access.refetch() : refetch())}
        isLoading={isLoading || access.isLoading}
        error={access.error ?? error}
        canManage={canManage}
        onCreate={() => setEditing("new")}
        onEdit={setEditing}
        onDelete={setDeleting}
        onOpenMembers={setViewing}
      />

      {editing !== null && (
        <GroupFormDialog
          orgId={orgId}
          group={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {viewing !== null && (
        <GroupMembersDialog
          orgId={orgId}
          group={viewing}
          canManage={canManage}
          onClose={() => setViewing(null)}
        />
      )}
      {deleting !== null && (
        <ConfirmDialog
          open
          onOpenChange={() => setDeleting(null)}
          title={t("deleteTitle", { name: deleting.name })}
          description={t("deleteBody")}
          confirmLabel={t("delete")}
          destructive
          loading={remove.isPending}
          onConfirm={() => confirmDelete(deleting)}
        />
      )}
    </div>
  );
}
