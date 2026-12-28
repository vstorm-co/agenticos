"use client";

import { Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { PeopleFaces } from "@/components/people/people-faces";
import { Figure } from "@/components/ui";
import { useMembers } from "@/hooks";
import { usePeoplePresenceRead } from "@/hooks/use-presence";
import { ROUTES } from "@/lib/constants";
import { seriesColor } from "@/lib/dashboard/system";
import type { PersonState } from "@/lib/presence-api";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import { StackedMeter } from "../primitives/stacked-meter";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const STATES: readonly PersonState[] = ["available", "meeting", "focus", "away", "offline"];

/**
 * Who in the organization can be reached now (#3902): how many are available,
 * the rest split by where they are, and the available people's faces. The
 * reader is left out, and somebody presence cannot place counts as offline.
 * The same reads the faces elsewhere make, so a face here moves as one does.
 */
export function ReachableWidget({ title, hint }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.reachable");
  const locale = useLocale();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const me = useAuthStore((state) => state.user?.id);
  const { members, isLoading, error, refetch } = useMembers(activeOrgId ?? "");
  const others = members.filter((member) => member.user_id !== me);
  const { presence, pending, failed, retry } = usePeoplePresenceRead(
    others.map((member) => member.user_id),
  );
  const stateOf = (userId: string) => presence.get(userId)?.state ?? "offline";
  const available = others.filter((member) => stateOf(member.user_id) === "available");
  const segments = STATES.map((state, index) => ({
    label: t(`states.${state}`),
    value: others.filter((member) => stateOf(member.user_id) === state).length,
    color: seriesColor(index),
  })).filter((segment) => segment.value > 0);

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={activeOrgId ? ROUTES.ORG_MEMBERS(activeOrgId) : undefined}
    >
      {isLoading || (others.length > 0 && pending) ? (
        <WidgetSkeleton variant="chart" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : failed ? (
        <WidgetErrorBody onRetry={retry} />
      ) : others.length === 0 ? (
        <WidgetEmptyBody
          icon={Users}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <div className="flex h-full flex-col gap-4">
          <Figure
            value={available.length.toLocaleString(locale)}
            unit={t("unit", { count: available.length })}
          />
          <StackedMeter segments={segments} />
          {available.length > 0 ? (
            <PeopleFaces
              people={available.map((member) => ({
                user_id: member.user_id,
                name: member.full_name || member.email,
                has_avatar: member.avatar_url !== null,
                avatar_color: member.avatar_color,
              }))}
            />
          ) : (
            <p className="text-muted-foreground text-xs">{t("nobody")}</p>
          )}
        </div>
      )}
    </WidgetFrame>
  );
}
