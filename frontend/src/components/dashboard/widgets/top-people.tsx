"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { displayName } from "@/components/orgs/member-identity";
import { EntityAvatar } from "@/components/ui";
import { MessagePerson } from "@/components/people/message-person";
import { useGroupMembers, usePeopleUsage, useUsageStats } from "@/hooks";
import type { Period } from "@/lib/dashboard/period";
import { ROUTES } from "@/lib/constants";
import { runsHref } from "@/lib/runs/filter-params";
import { useAuthStore, useOrgStore } from "@/stores";
import type { PersonUsageRow } from "@/types/stats";
import { CardRows } from "../primitives/card-rows";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 5;

/**
 * Who used agents in the window, most runs first, and how many of the members
 * that is. The adoption question answered with names rather than a total.
 */
export function TopPeopleWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.top-people");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const window = { from: period.from, to: period.to };
  const filter = { agentId: options?.agentId, groupId: options?.groupId };
  const { byUser, isLoading, error, refetch } = usePeopleUsage(window, { limit: SHOWN, filter });
  // In the cache already for the cards beside this one, so the two never disagree.
  const { usage } = useUsageStats(window, { filter });
  const active = usage?.active_users;

  return (
    <WidgetFrame
      title={title}
      suffix={
        active && active.active > 0
          ? t("active", { active: active.active, total: active.total_members })
          : null
      }
      seeAll={
        options?.groupId
          ? ROUTES.GROUP_DETAIL(options.groupId)
          : orgId
            ? ROUTES.ORG_MEMBERS(orgId)
            : undefined
      }
      seeAllLabel={t("all")}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : options?.groupId && orgId ? (
        <GroupPeople orgId={orgId} groupId={options.groupId} usage={byUser} period={period} />
      ) : byUser.length === 0 ? (
        <WidgetEmpty
          widget="top-people"
          options={options}
          period={usage?.first_run_at ? period : undefined}
        />
      ) : (
        <CardRows
          next="top-people"
          rows={byUser.map((person) => ({
            id: person.user_id,
            mark: <Face userId={person.user_id} name={displayName(person)} />,
            title: displayName(person),
            sub: t("runs", { count: person.runs }),
            end: formatMoney(Number(person.cost_usd), locale),
            href: runsHref({
              period,
              filters: { userId: person.user_id },
              ...(options?.agentId ? { agentId: options.agentId } : {}),
            }),
          }))}
        />
      )}
    </WidgetFrame>
  );
}

function Face({ userId, name }: { userId: string; name: string }) {
  return (
    <EntityAvatar
      seed={userId}
      name={name}
      imageSrc={`/api/users/avatar/${userId}`}
      hasImage
      className="size-8 text-xs"
      ariaHidden
    />
  );
}

/**
 * Everybody in one group, those who ran nothing included: they are who a group's
 * lead writes to, so their row has a way to.
 */
function GroupPeople({
  orgId,
  groupId,
  usage,
  period,
}: {
  orgId: string;
  groupId: string;
  usage: PersonUsageRow[];
  period: Period;
}) {
  const t = useTranslations("dashboard.widgets.top-people");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const me = useAuthStore((state) => state.user?.id);
  const { members, isLoading } = useGroupMembers(orgId, groupId);
  if (isLoading) return <WidgetSkeleton />;
  const spent = new Map(usage.map((person) => [person.user_id, person]));
  const rows = members
    .map((member) => ({ member, used: spent.get(member.user_id) }))
    .sort((a, b) => (b.used?.runs ?? 0) - (a.used?.runs ?? 0))
    .slice(0, SHOWN);
  return (
    <CardRows
      rows={rows.map(({ member, used }) => ({
        id: member.user_id,
        mark: <Face userId={member.user_id} name={displayName(member)} />,
        title: displayName(member),
        sub: t("runs", { count: used?.runs ?? 0 }),
        ...(used
          ? {
              end: formatMoney(Number(used.cost_usd), locale),
              href: runsHref({ period, filters: { userId: member.user_id } }),
            }
          : {
              end: member.user_id === me ? null : <MessagePerson userId={member.user_id} inRow />,
            }),
      }))}
    />
  );
}
