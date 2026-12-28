"use client";

import { useLocale, useTranslations } from "next-intl";

import type { Permission } from "@/types/permissions";

type PermissionRow = { permission: Permission; label: string | null };

/** The server can add permissions before this console knows their names. Keep the ID searchable. */
export function usePermissionLabel() {
  const t = useTranslations("pages.orgs");
  return (permission: string): string | null => {
    const [area, ...action] = permission.split(":");
    const operation = action.join("_");
    if (!t.has(`permissionArea.${area}`) || !t.has(`permissionAction.${operation}`)) return null;
    return [t(`permissionArea.${area}`), t(`permissionAction.${operation}`)].join(" · ");
  };
}

export function usePermissionRows(permissions: Permission[], query: string): PermissionRow[] {
  const name = usePermissionLabel();
  const locale = useLocale();
  const needle = query.trim().toLocaleLowerCase(locale);
  const id = query.trim().toLowerCase();
  return permissions
    .map((permission) => ({ permission, label: name(permission) }))
    .filter(
      ({ permission, label }) =>
        permission.toLowerCase().includes(id) || label?.toLocaleLowerCase(locale).includes(needle),
    );
}

export function PermissionLabel({
  permission,
  label,
  scopeHint,
}: PermissionRow & { scopeHint?: string }) {
  return (
    <span className="flex min-w-0 flex-col gap-0.5 [overflow-wrap:anywhere]">
      {label && <span className="text-sm font-medium">{label}</span>}
      <span className="text-muted-foreground text-xs font-normal">
        <code className="font-mono">{permission}</code> {scopeHint}
      </span>
    </span>
  );
}
