"use client";

import { useLocale, useTranslations } from "next-intl";

import { Figure } from "@/components/ui";

import { useMembers } from "@/hooks";
import { useOrgStore } from "@/stores";
import { heldRoleKey } from "@/lib/assignable-roles";
import { ROUTES } from "@/lib/constants";
import { resolveStyle } from "@/lib/dashboard/registry";
import { seriesColor } from "@/lib/dashboard/system";
import { BarList } from "../primitives/bar-list";
import { StackedMeter } from "../primitives/stacked-meter";
import { WidgetFrame } from "../widget-frame";
import { Users } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const ROLE_ORDER = ["owner", "admin", "builder", "operator", "member", "viewer"] as const;

/** Count the built-in roles in catalog order, then custom roles by their stable IDs. */
export function MembersWidget({ title, hint, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.members");
  const locale = useLocale();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { members, total, isLoading, error, refetch } = useMembers(activeOrgId ?? "");
  const style = resolveStyle("members", options?.style);

  const split = new Map<string, { label: string; value: number }>();
  for (const role of ROLE_ORDER) split.set(role, { label: t(`roles.${role}`), value: 0 });
  for (const member of members) {
    const key = heldRoleKey(member);
    const bucket = split.get(key);
    if (bucket) bucket.value++;
    else split.set(key, { label: member.custom_role_name ?? member.role, value: 1 });
  }
  const items = [...split.values()].filter((item) => item.value > 0);

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={activeOrgId ? ROUTES.ORG_MEMBERS(activeOrgId) : undefined}
    >
      {isLoading ? (
        <WidgetSkeleton variant="chart" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : total <= 1 ? (
        <WidgetEmptyBody
          icon={Users}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <div className="flex h-full flex-col gap-4">
          <Figure value={total.toLocaleString(locale)} unit={t("unit", { count: total })} />
          {style === "bars" ? (
            <BarList items={items} />
          ) : (
            <StackedMeter
              segments={items.map((item, index) => ({ ...item, color: seriesColor(index) }))}
            />
          )}
        </div>
      )}
    </WidgetFrame>
  );
}
