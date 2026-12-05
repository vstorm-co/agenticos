"use client";

import { useTranslations } from "next-intl";
import { NAV_GROUPS, presentedNavigation } from "@/lib/nav-sections";
import { cn } from "@/lib/utils";
import type { Permission } from "@/types/permissions";

/**
 * The sidebar a selection produces, as rows without links.
 *
 * Organization settings preview a role with it and My navigation previews the
 * person's own draft, so both answer with the sidebar's own filter: the
 * selection, then the permission each entry needs.
 */
export function ConsoleNavigationPreviewList({
  selection,
  can,
  className,
}: {
  selection: readonly string[];
  can: (permission: Permission) => boolean;
  className?: string;
}) {
  const nav = useTranslations("nav");
  const preview = useTranslations("consoleExperience.rolePreview");
  const items = presentedNavigation(
    NAV_GROUPS.filter((group) => !group.adminOnly && !group.switcherOnly),
    selection,
  )
    .flatMap((group) => group.items)
    .filter((item) => !item.permission || can(item.permission));
  return (
    <ul className={cn("space-y-1", className)}>
      {items.map((item) => (
        <li
          key={item.labelKey}
          className="flex min-w-0 items-center gap-2 rounded-md px-2 py-2 text-sm"
        >
          <item.icon className="text-muted-foreground size-4 shrink-0" aria-hidden />
          {nav(item.labelKey)}
        </li>
      ))}
      {items.length === 0 && (
        <li className="text-muted-foreground text-sm">{preview("emptyNavigation")}</li>
      )}
    </ul>
  );
}
