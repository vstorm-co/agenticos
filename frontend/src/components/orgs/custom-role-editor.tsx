"use client";

import { useMemo, useState } from "react";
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
  Input,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/components/ui";
import { PermissionLabel, usePermissionLabel, usePermissionRows } from "./permission-label";
import { FormField } from "@/components/ui/form-field";
import { useCustomRoleMutations, usePermissions } from "@/hooks";
import { SCOPE_RANK } from "@/lib/assignable-roles";
import { DIALOG_BODY, DIALOG_FILL, DIALOG_WIDE } from "@/lib/dialog-sizes";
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
  const [grantedOnly, setGrantedOnly] = useState(false);
  const keys = useTranslations("apiKeys");

  const excluded = new Set(catalog.not_in_custom_roles ?? []);
  const resource = new Set(catalog.resource_permissions);
  const offered = usePermissionRows(catalog.all_permissions, query).filter(
    ({ permission }) => !excluded.has(permission) && (!grantedOnly || draft[permission]),
  );
  const { gains, losses } = roleChanges(original, draft);
  const permissionLabel = usePermissionLabel();
  const describe = (permission: string) => {
    const name = permissionLabel(permission) ?? permission;
    const before = original[permission];
    const after = draft[permission];
    if (!before || !after) return name;
    return name + " (" + t("scope." + before) + " → " + t("scope." + after) + ")";
  };
  // Keep the original definition and version together as the catalog refreshes.
  const holders = role?.custom_role_id
    ? (catalog.roles.find((entry) => entry.custom_role_id === role.custom_role_id)?.holder_count ??
      0)
    : 0;
  const pending = create.isPending || update.isPending;

  const choose = (permission: string, scope: PermissionScope) =>
    setDraft((current) => {
      const next = { ...current };
      if (scope === "none") delete next[permission];
      else next[permission] = scope;
      return next;
    });

  const save = (event: React.FormEvent) => {
    event.preventDefault();
    if (pending || !name.trim()) return;
    const input = {
      name: name.trim(),
      description: description.trim() || null,
      permissions: draft,
    };
    if (role?.custom_role_id) {
      update.mutate(
        {
          roleId: role.custom_role_id,
          input: {
            expected_version: role.version ?? undefined,
            ...(input.name !== role.name && { name: input.name }),
            ...(input.description !== (role.description ?? null) && {
              description: input.description,
            }),
            ...((gains.length || losses.length) && { permissions: draft }),
          },
        },
        { onSuccess: onClose },
      );
    } else {
      create.mutate(input, { onSuccess: onClose });
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !pending && onClose()}>
      <DialogContent className={cn(DIALOG_WIDE, DIALOG_FILL)}>
        <DialogHeader>
          <DialogTitle>{role ? t("editCustomRole") : t("newCustomRole")}</DialogTitle>
          <DialogDescription>{t("customRoleEditorBody")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="flex min-h-0 flex-1 flex-col gap-4">
          <div className={cn(DIALOG_BODY, "space-y-4")}>
            <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] sm:gap-4">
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
                  rows={1}
                  className="min-h-10"
                  onChange={(event) => setDescription(event.target.value)}
                />
              </FormField>
            </div>
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-medium">{t("customRolePermissions")}</h3>
                <span className="text-muted-foreground text-xs tabular-nums">
                  {keys("scopeCount", { count: Object.keys(draft).length })}
                </span>
              </div>
              <div className="bg-card sticky top-0 z-10 flex flex-wrap items-center gap-x-4 gap-y-2 py-1">
                <div
                  className="min-w-0 flex-1 basis-44"
                  onKeyDownCapture={(event) => {
                    if (event.key === "Enter" && event.target instanceof HTMLInputElement)
                      event.preventDefault();
                  }}
                >
                  <SearchInput
                    className="sm:w-full"
                    value={query}
                    onChange={setQuery}
                    placeholder={t("searchPermissions")}
                  />
                </div>
                <label className="flex cursor-pointer items-center gap-2 py-1 text-[13px]">
                  <Checkbox
                    checked={grantedOnly}
                    onCheckedChange={(checked) => setGrantedOnly(checked === true)}
                  />
                  {t("grantedOnly")}
                </label>
              </div>
              <ul
                className="divide-border divide-y rounded-lg border"
                data-tour="custom-role-permissions"
              >
                {offered.length === 0 && (
                  <li className="text-muted-foreground px-3 py-6 text-center text-sm">
                    {t("noPermissionsMatch")}
                  </li>
                )}
                {offered.map(({ permission, label }) => {
                  const own = scopeOf(permission);
                  const scopes = resource.has(permission)
                    ? RESOURCE_SCOPES
                    : (["all"] as Granted[]);
                  const choices = scopes.filter((scope) => SCOPE_RANK[scope] <= SCOPE_RANK[own]);
                  return (
                    <li
                      key={permission}
                      className="hover:bg-muted/40 flex scroll-mt-24 items-center justify-between gap-3 px-3 py-2.5 first:rounded-t-lg last:rounded-b-lg"
                    >
                      <PermissionLabel permission={permission} label={label} />
                      <Select
                        value={draft[permission] ?? "none"}
                        onValueChange={(scope) => choose(permission, scope as PermissionScope)}
                        disabled={choices.length === 0}
                      >
                        <SelectTrigger
                          className="h-8 w-32 shrink-0"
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
            <div
              role="status"
              className="bg-muted/40 max-h-[20dvh] shrink-0 scrollbar-thin space-y-1 overflow-y-auto rounded-lg border p-3 text-xs leading-5 [overflow-wrap:anywhere]"
            >
              <p className="font-medium">{t("customRoleReaches", { count: holders })}</p>
              {gains.length > 0 ? (
                <p>{t("customRoleGains", { permissions: gains.map(describe).join(", ") })}</p>
              ) : null}
              {losses.length > 0 ? (
                <p>{t("customRoleLoses", { permissions: losses.map(describe).join(", ") })}</p>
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
