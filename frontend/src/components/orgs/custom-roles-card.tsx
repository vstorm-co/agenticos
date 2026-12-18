"use client";

import { useState } from "react";
import { KeyRound, Pencil, Plus, Trash2, Users } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Badge, ConfirmDialog, IconButton } from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import { useCustomRoleMutations } from "@/hooks";
import type { RoleCatalog, RoleDefinition } from "@/types/permissions";

import { CustomRoleEditor } from "./custom-role-editor";

type DefinedRole = RoleDefinition & { custom_role_id: string };

/**
 * The organization's own roles, beside the built-in ones the matrix shows.
 *
 * Everybody sees them, as everybody sees the matrix; the create, edit and delete
 * controls render only for somebody who may manage roles (`can_manage_roles`,
 * the server's own answer - Owner or Admin, signed in as themselves). Deleting a
 * role somebody holds is refused by the server, which names what still uses it.
 */
export function CustomRolesCard({
  catalog,
  currentRoleId,
}: {
  catalog: RoleCatalog;
  currentRoleId?: string | null;
}) {
  const summary = useTranslations("roleSummary");
  const keys = useTranslations("apiKeys");
  const t = useTranslations("pages.orgs");
  const { remove } = useCustomRoleMutations();
  const [editing, setEditing] = useState<RoleDefinition | "new" | null>(null);
  const [deleting, setDeleting] = useState<DefinedRole | null>(null);
  const roles = catalog.roles.filter((role): role is DefinedRole => Boolean(role.custom_role_id));
  const manages = catalog.can_manage_roles === true;

  return (
    <SectionCard
      framed
      tour="org-custom-roles"
      title={t("customRoles")}
      description={t("customRolesBody")}
      action={
        manages ? (
          <Button size="sm" onClick={() => setEditing("new")} data-tour="org-custom-roles-new">
            <Plus aria-hidden />
            {t("newCustomRole")}
          </Button>
        ) : undefined
      }
    >
      {roles.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("noCustomRoles")}</p>
      ) : (
        <ul className="divide-y">
          {roles.map((role) => (
            <li
              key={role.custom_role_id}
              className="flex min-w-0 items-center gap-3 py-3 first:pt-0 last:pb-0"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="min-w-0 text-sm font-medium [overflow-wrap:anywhere]">
                    {role.name}
                  </span>
                  {role.custom_role_id === currentRoleId && (
                    <Badge variant="secondary">{summary("you")}</Badge>
                  )}
                </div>
                {role.description && (
                  <p className="text-muted-foreground text-[13px] leading-5 [overflow-wrap:anywhere]">
                    {role.description}
                  </p>
                )}
                <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                  <span className="inline-flex items-center gap-1.5">
                    <Users className="size-3.5" aria-hidden />
                    {t("customRoleHolders", { count: role.holder_count ?? 0 })}
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <KeyRound className="size-3.5" aria-hidden />
                    {keys("scopeCount", {
                      count: role.permissions.filter((p) => p.scope !== "none").length,
                    })}
                  </span>
                </div>
              </div>
              {manages ? (
                <div className="flex shrink-0 gap-1">
                  <IconButton
                    aria-label={t("editCustomRoleNamed", { name: role.name })}
                    onClick={() => setEditing(role)}
                  >
                    <Pencil className="h-4 w-4" aria-hidden />
                  </IconButton>
                  <IconButton
                    aria-label={t("deleteCustomRoleNamed", { name: role.name })}
                    onClick={() => setDeleting(role)}
                  >
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </IconButton>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {editing !== null ? (
        <CustomRoleEditor
          catalog={catalog}
          role={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {deleting ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setDeleting(null)}
          title={t("deleteCustomRoleNamed", { name: deleting.name })}
          description={t("deleteCustomRoleBody")}
          confirmLabel={t("deleteCustomRole")}
          destructive
          loading={remove.isPending}
          onConfirm={async () => {
            await remove.mutateAsync(deleting.custom_role_id).catch(() => undefined);
            setDeleting(null);
          }}
        />
      ) : null}
    </SectionCard>
  );
}
