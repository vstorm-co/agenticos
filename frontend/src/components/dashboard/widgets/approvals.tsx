"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { useApprovals } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { toolLabel } from "@/lib/tool-catalog";
import { timeAgo } from "@/lib/utils";
import { Button } from "@/components/ui";
import { AgentFace } from "../agent-face";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { visibleHandle } from "@/lib/asked-in-chat";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/**
 * Tool calls parked on a person. Review links to the queue rather than
 * deciding inline - a decision deserves the arguments in full, which the
 * runs page shows and a dashboard row cannot. This card earns its place by
 * being empty.
 */
export function ApprovalsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.approvals");
  const tTime = useTranslations("time");
  const tTools = useTranslations("chat.tools");
  const locale = useLocale();
  const { approvals, total, isLoading, error, refetch } = useApprovals();

  const waiting = (approval: (typeof approvals)[number], since: string) => {
    const ago = timeAgo(since, tTime, locale);
    const asker = approval.asked_in_chat;
    if (asker) {
      const handle = visibleHandle(asker);
      return t("forChatAccount", {
        name: asker.name,
        hasHandle: handle ? "yes" : "no",
        handle: handle ?? "",
        ago,
      });
    }
    return approval.triggered_by_email
      ? t("forPerson", { email: approval.triggered_by_email, ago })
      : t("waiting", { ago });
  };

  return (
    <WidgetFrame
      title={title}
      suffix={total > SHOWN ? total : null}
      seeAll={seeAll}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : approvals.length === 0 ? (
        <WidgetEmpty widget="approvals" />
      ) : (
        <CardRows
          rows={approvals.slice(0, SHOWN).map((approval) => ({
            id: approval.id,
            mark: <AgentFace agentId={approval.agent_id} className="size-8" />,
            title: [toolLabel(approval.tool_id, tTools), approval.account]
              .filter(Boolean)
              .join(" · "),
            sub: [
              approval.subagent_name ?? approval.agent_name ?? t("someAgent"),
              approval.created_at ? waiting(approval, approval.created_at) : null,
            ]
              .filter(Boolean)
              .join(" · "),
            end: (
              <Button asChild size="sm" variant="secondary">
                <Link href={`${ROUTES.RUNS}?tab=approvals`}>{t("review")}</Link>
              </Button>
            ),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
