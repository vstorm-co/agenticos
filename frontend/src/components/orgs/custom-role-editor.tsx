"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/components/ui";
import { FormField } from "@/components/ui/form-field";
import { useCustomRoleMutations, usePermissions } from "@/hooks";
import { SCOPE_RANK } from "@/lib/assignable-roles";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_WIDE } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { PermissionScope, RoleCatalog, RoleDefinition } from "@/types/permissions";

type Granted = Exclude<PermissionScope, "none">;
type Draft = Record<string, Granted>;

const RESOURCE_SCOPES: Granted[] = ["own", "shared", "team", "all"];

function draftOf(role: RoleDefinition | undefined): Draft {
  const draft: Draft = {};
  for (const entry of role?.permissions ?? []) {
    if (entry.scope !== "none") draft[entry.permission] = entry.scope;
  }
  return draft;
}

/** What saving would change for the people holding the role: gained or widened, and lost or narrowed. */
export function roleChanges(before: Draft, after: Draft) {
  const gains: string[] = [];
  const losses: string[] = [];
  for (const permission of new Set([...Object.keys(before), ...Object.keys(after)])) {
    const was = SCOPE_RANK[before[permission] ?? "none"];
    const now = SCOPE_RANK[after[permission] ?? "none"];
    if (now > was) gains.push(permission);
    if (now < was) losses.push(permission);
  }
  return { gains: gains.sort(), losses: losses.sort() };
}

/**
 * Define a custom role, or change one.
 *
 * A permission is offered only as widely as the caller holds it themselves, and
 * never one of `not_in_custom_roles` - the server refuses anything wider than the
 * editor's own role, so the form does not offer it. Before a change is saved the
 * dialog says how many people hold the role and what they gain or lose, because
 * the change reaches all of them, and their API keys, from their next request.
 */
export function CustomRoleEditor({
  catalog,
  role,
  onClose,
}: {
  catalog: RoleCatalog;
  /** The role to change; absent to define a new one. */
  role?: RoleDefinition;
  onClose: () => void;
}) {
  const t = useTranslations("pages.orgs");
  const { scopeOf } = usePermissions();
  const { create, update } = useCustomRoleMutations();
  const original = useMemo(() => draftOf(role), [role]);
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [draft, setDraft] = useState<Draft>(original);
  const [query, setQuery] = useState("");

  const excluded = new Set(catalog.not_in_custom_roles ?? []);
  const resource = new Set(catalog.resource_permissions);
  const offered = catalog.all_permissions.filter(
    (permission) =>
      !excluded.has(permission) && permission.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const { gains, losses } = roleChanges(original, draft);
  const holders = role?.holder_count ?? 0;
  const pending = create.isPending || update.isPending;

  const choose = (permission: string, scope: PermissionScope) =>
    setDraft((current) => {
      const next = { ...current };
      if (scope === "none") delete next[permission];
      else next[permission] = scope;
      return next;
    });

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    const input = {
      name: name.trim(),
      description: description.trim() || null,
      permissions: draft,
    };
    if (role?.custom_role_id) await update.mutateAsync({ roleId: role.custom_role_id, input });
    else await create.mutateAsync(input);
    onClose();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !pending && onClose()}>
      <DialogContent className={cn(DIALOG_WIDE, DIALOG_COLUMN)}>
        <DialogHeader>
          <DialogTitle>{role ? t("editCustomRole") : t("newCustomRole")}</DialogTitle>
          <DialogDescription>{t("customRoleEditorBody")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="flex min-h-0 flex-1 flex-col gap-4">
          <div className={cn(DIALOG_BODY, "space-y-4")}>
            <FormField label={t("customRoleName")} htmlFor="custom-role-name">
              <Input
                id="custom-role-name"
                value={name}
                maxLength={64}
                onChange={(event) => setName(event.target.value)}
              />
            </FormField>
            <FormField label={t("customRoleDescription")} htmlFor="custom-role-description">
              <Textarea
                id="custom-role-description"
                value={description}
                maxLength={500}
                rows={2}
                onChange={(event) => setDescription(event.target.value)}
              />
            </FormField>
            <div className="space-y-2">
              <Label>{t("customRolePermissions")}</Label>
              <SearchInput value={query} onChange={setQuery} placeholder={t("searchPermissions")} />
              <ul className="divide-y rounded-md border" data-tour="custom-role-permissions">
                {offered.map((permission) => {
                  const own = scopeOf(permission);
                  const scopes = resource.has(permission)
                    ? RESOURCE_SCOPES
                    : (["all"] as Granted[]);
                  const choices = scopes.filter((scope) => SCOPE_RANK[scope] <= SCOPE_RANK[own]);
                  return (
                    <li
                      key={permission}
                      className="flex items-center justify-between gap-3 px-3 py-2"
                    >
                      <span className="font-mono text-xs [overflow-wrap:anywhere]">
                        {permission}
                      </span>
                      <Select
                        value={draft[permission] ?? "none"}
                        onValueChange={(scope) => choose(permission, scope as PermissionScope)}
                        disabled={choices.length === 0}
                      >
                        <SelectTrigger
                          className="h-8 w-32"
                          aria-label={t("scopeFor", { permission })}
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="none">{t("scopeNone")}</SelectItem>
                          {choices.map((scope) => (
                            <SelectItem key={scope} value={scope}>
                              {resource.has(permission) ? t(`scope.${scope}`) : t("scopeOn")}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </li>
                  );
                })}
              </ul>
            </div>
          </div>
          {role && (gains.length > 0 || losses.length > 0) ? (
            <div role="status" className="bg-muted/40 space-y-1 rounded-md border p-3 text-xs">
              <p className="font-medium">{t("customRoleReaches", { count: holders })}</p>
              {gains.length > 0 ? (
                <p>{t("customRoleGains", { permissions: gains.join(", ") })}</p>
              ) : null}
              {losses.length > 0 ? (
                <p>{t("customRoleLoses", { permissions: losses.join(", ") })}</p>
              ) : null}
              <p className="text-muted-foreground">{t("customRoleKeysToo")}</p>
            </div>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
              {t("cancelCustomRole")}
            </Button>
            <Button type="submit" disabled={pending || name.trim() === ""}>
              {role ? t("saveCustomRole") : t("createCustomRole")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
