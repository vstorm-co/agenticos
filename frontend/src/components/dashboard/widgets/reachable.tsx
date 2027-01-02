"use client";

import { useTranslations } from "next-intl";

import { useMembers } from "@/hooks";
import { usePeoplePresenceRead } from "@/hooks/use-presence";
import { ROUTES } from "@/lib/constants";
import type { PersonState } from "@/lib/presence-api";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { displayName } from "@/components/orgs/member-identity";
import { EntityAvatar } from "@/components/ui";
import { CardRows } from "../primitives/card-rows";
import { StatusWord, type StatusTone } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/** Whoever can answer now first. */
const RANK: Record<PersonState, number> = {
  available: 0,
  focus: 1,
  meeting: 2,
  away: 3,
  offline: 4,
};
const TONE: Record<PersonState, StatusTone> = {
  available: "ok",
  focus: "warn",
  meeting: "warn",
  away: "neutral",
  offline: "neutral",
};

/**
 * Who in the organization can be reached now (#3902): how many are available,
 * the rest split by where they are, and the available people's faces. The
 * reader is left out, and somebody presence cannot place counts as offline.
 * The same reads the faces elsewhere make, so a face here moves as one does.
 */
export function ReachableWidget({ title, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.reachable");
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const me = useAuthStore((state) => state.user?.id);
  const { members, isLoading, error, refetch } = useMembers(activeOrgId ?? "");
  const others = members.filter((member) => member.user_id !== me);
  const { presence, pending, failed, retry } = usePeoplePresenceRead(
    others.map((member) => member.user_id),
  );
  const stateOf = (userId: string) => presence.get(userId)?.state ?? "offline";
  const available = others.filter((member) => stateOf(member.user_id) === "available").length;

  return (
    <WidgetFrame
      title={title}
      suffix={available > 0 ? available : null}
      options={options}
      seeAll={activeOrgId ? ROUTES.ORG_MEMBERS(activeOrgId) : undefined}
    >
      {isLoading || (others.length > 0 && pending) ? (
        <WidgetSkeleton shape="bars" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : failed ? (
        <WidgetErrorBody onRetry={retry} />
      ) : others.length === 0 ? (
        <WidgetEmpty widget="reachable" />
      ) : (
        <CardRows
          rows={others
            .toSorted((a, b) => RANK[stateOf(a.user_id)] - RANK[stateOf(b.user_id)])
            .slice(0, SHOWN)
            .map((member) => {
              const state = stateOf(member.user_id);
              return {
                id: member.user_id,
                mark: (
                  <EntityAvatar
                    seed={member.user_id}
                    colorSlot={member.avatar_color}
                    name={displayName(member)}
                    imageSrc={`/api/users/avatar/${member.user_id}`}
                    hasImage={member.avatar_url !== null}
                    className="size-8 text-xs"
                    ariaHidden
                  />
                ),
                title: displayName(member),
                end: <StatusWord tone={TONE[state]}>{t(`states.${state}`)}</StatusWord>,
              };
            })}
        />
      )}
    </WidgetFrame>
  );
}
