"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMembers } from "@/hooks";
import { useOrgStore } from "@/stores";
import { heldRoleKey } from "@/lib/assignable-roles";
import { ROUTES } from "@/lib/constants";
import { resolveStyle } from "@/lib/dashboard/registry";
import { seriesColor } from "@/lib/dashboard/system";
import { BarList } from "../primitives/bar-list";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardFigure } from "../primitives/card-figure";
import { SplitList } from "../primitives/split-list";
import type { DashboardWidgetProps } from "./types";

const ROLE_ORDER = ["owner", "admin", "builder", "operator", "member", "viewer"] as const;

/** Count the built-in roles in catalog order, then custom roles by their stable IDs. */
export function MembersWidget({ title, options }: DashboardWidgetProps) {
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
      seeAll={activeOrgId ? ROUTES.ORG_MEMBERS(activeOrgId) : undefined}
      seeAllLabel={t("manage")}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton shape="bars" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : total <= 1 ? (
        <WidgetEmpty widget="members" />
      ) : (
        <>
          <CardFigure value={total.toLocaleString(locale)}>
            {t("unit", { count: total })}
          </CardFigure>
          <div className="mt-3">
            {style === "bars" ? (
              <BarList items={items} />
            ) : (
              <SplitList
                parts={items.map((item, index) => ({
                  id: item.label,
                  label: item.label,
                  value: item.value,
                  color: seriesColor(index),
                }))}
              />
            )}
          </div>
        </>
      )}
    </WidgetFrame>
  );
}
