"use client";

import { useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ConfirmDialog,
  IconButton,
} from "@/components/ui";
import { useCustomRoleMutations } from "@/hooks";
import type { RoleCatalog, RoleDefinition } from "@/types/permissions";

import { CustomRoleEditor } from "./custom-role-editor";

/**
 * The organization's own roles, beside the built-in ones the matrix shows.
 *
 * Everybody sees them, as everybody sees the matrix; the create, edit and delete
 * controls render only for somebody who may manage roles (`can_manage_roles`,
 * the server's own answer - Owner or Admin, signed in as themselves). Deleting a
 * role somebody holds is refused by the server, which names what still uses it.
 */
export function CustomRolesCard({ catalog }: { catalog: RoleCatalog }) {
  const t = useTranslations("pages.orgs");
  const { remove } = useCustomRoleMutations();
  const [editing, setEditing] = useState<RoleDefinition | "new" | null>(null);
  const [deleting, setDeleting] = useState<RoleDefinition | null>(null);
  const roles = catalog.roles.filter((role) => role.custom_role_id);
  const manages = catalog.can_manage_roles === true;

  return (
    <Card data-tour="org-custom-roles">
      <CardHeader className="flex flex-row items-start justify-between gap-3 border-b px-5 py-4">
        <div className="space-y-1">
          <CardTitle className="text-sm">{t("customRoles")}</CardTitle>
          <CardDescription className="text-xs">{t("customRolesBody")}</CardDescription>
        </div>
        {manages ? (
          <Button size="sm" onClick={() => setEditing("new")} data-tour="org-custom-roles-new">
            <Plus className="h-4 w-4" aria-hidden />
            {t("newCustomRole")}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="p-0">
        {roles.length === 0 ? (
          <p className="text-muted-foreground px-5 py-4 text-sm">{t("noCustomRoles")}</p>
        ) : (
          <ul className="divide-y">
            {roles.map((role) => (
              <li key={role.custom_role_id} className="flex items-center gap-3 px-5 py-3">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium [overflow-wrap:anywhere]">{role.name}</p>
                  <p className="text-muted-foreground text-xs">
                    {t("customRoleHolders", { count: role.holder_count ?? 0 })}
                    {role.description ? ` · ${role.description}` : null}
                  </p>
                </div>
                {manages ? (
                  <div className="flex gap-1">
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
      </CardContent>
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
            await remove.mutateAsync(deleting.custom_role_id as string).catch(() => undefined);
            setDeleting(null);
          }}
        />
      ) : null}
    </Card>
  );
}
