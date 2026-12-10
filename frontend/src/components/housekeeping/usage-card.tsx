"use client";

import { Activity } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { useMoney } from "@/components/providers/currency-provider";
import { AgentLinkList } from "@/components/agents/agent-link-list";
import { Button } from "@/components/ui";
import { useMembers } from "@/hooks/use-members";
import { useTenantId } from "@/hooks/use-organizations";
import { useHousekeepingDecisions, useResourceUsage } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type {
  HousekeepingFinding,
  HousekeepingKeep,
  HousekeepingResourceType,
  PlannedPause,
} from "@/lib/housekeeping-api";
import { timeAgo } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { FindingActions, type FindingAction } from "./finding-actions";
import { FindingBadge } from "./finding-badge";
import { HousekeepingNotice } from "./housekeeping-notice";
import { PlannedPauseBadge, PlannedPauseMenu } from "./planned-pause";

/** How the card words a use, by what using the resource means. */
const READ_COPY = { never: "neverRead", last: "lastRead", lastBy: "lastReadBy" } as const;
const USE_COPY: Partial<
  Record<HousekeepingResourceType, { never: string; last: string; lastBy: string }>
> = {
  knowledge_base: { never: "neverSearched", last: "lastSearched", lastBy: "lastSearchedBy" },
  agent: { never: "neverRun", last: "lastRun", lastBy: "lastRunBy" },
  skill: { never: "neverLoaded", last: "lastLoaded", lastBy: "lastLoadedBy" },
  mcp_connection: { never: "neverCalled", last: "lastCalled", lastBy: "lastCalledBy" },
  channel_bot: { never: "neverMessaged", last: "lastMessaged", lastBy: "lastMessaged" },
  eval_suite: { never: "neverChecked", last: "lastChecked", lastBy: "lastChecked" },
  workflow: { never: "neverRun", last: "lastRun", lastBy: "lastRun" },
};

interface UsageCardProps {
  resourceType: HousekeepingResourceType;
  resourceId: string;
  /**
   * The suggestion and planned pause the page shows for the resource, with what its
   * own controls can do about them; without it the card reports usage alone.
   */
  review?: UsageReview;
}

/** What a page that reviews its resource in the Usage card hands it. */
export interface UsageReview {
  /** A suggestion that still fits the resource as it stands. */
  finding?: HousekeepingFinding;
  /** A pause housekeeping has planned and not yet made. */
  plannedPause?: PlannedPause;
  actions: FindingAction[];
  /** Pauses the resource now, offered beside the planned pause. */
  onPauseNow?: () => void;
}

/**
 * When a routine's output was last read, a knowledge base last searched, an
 * agent last run, a skill last loaded, an MCP server last called, a channel bot
 * last messaged, an eval suite or a workflow last run, and by whom; what it
 * ran or synced and cost in 30 days; what a workflow uses; and the keep that
 * holds back its suggestions. Nothing renders until the usage has loaded, and nothing on a
 * failed read: what it sits in stands without it.
 *
 * It takes the warning tone, with the Review menu in its action column, while a keep,
 * or a suggestion or planned pause the page hands it, concerns the resource, and the
 * neutral one otherwise.
 */
export function UsageCard({ resourceType, resourceId, review: reviewing }: UsageCardProps) {
  const t = useTranslations("housekeeping.usage");
  const tHousekeeping = useTranslations("housekeeping");
  const tTime = useTranslations("time");
  const tErrors = useTranslations("errors");
  const tWorkflows = useTranslations("pages.workflows");
  const locale = useLocale();
  const money = useMoney();
  const me = useAuthStore((state) => state.user?.id);
  const orgId = useTenantId();
  const { data: usage } = useResourceUsage(resourceType, resourceId);
  const readerId = usage?.last_used_by_user_id ?? null;
  const { members } = useMembers(readerId !== null && readerId !== me ? (orgId ?? "") : "");
  const { revoke, unmute } = useHousekeepingDecisions();
  const finding = reviewing?.finding;
  const pausing = reviewing?.plannedPause;
  const review = finding ? (
    <FindingActions finding={finding} actions={reviewing?.actions ?? []} plannedPause={pausing} />
  ) : (
    pausing && <PlannedPauseMenu pause={pausing} onPauseNow={reviewing?.onPauseNow} />
  );
  const badges = finding && (
    <div className="flex flex-wrap items-center gap-2">
      <FindingBadge finding={finding} />
      {pausing && <PlannedPauseBadge pause={pausing} />}
    </div>
  );
  // The suggestion and its menu stand without the usage: a failed read leaves them.
  if (!usage) {
    return finding || pausing ? (
      <HousekeepingNotice
        role="region"
        aria-label={t("title")}
        icon={Activity}
        title={t("title")}
        actions={review}
      >
        {badges}
      </HousekeepingNotice>
    ) : null;
  }
  const keep = usage.keep;

  const searched = resourceType === "knowledge_base";
  const bound =
    resourceType === "skill" || resourceType === "mcp_connection" || resourceType === "channel_bot";
  const copy = USE_COPY[resourceType] ?? READ_COPY;
  const reader =
    readerId === null
      ? null
      : readerId === me
        ? t("you")
        : (members.find((member) => member.user_id === readerId)?.full_name ?? null);
  const dateFormat = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  const delegators = usage.dependants
    .filter((dependant) => dependant.resource_type === "agent")
    .map((dependant) => ({ id: dependant.resource_id, name: dependant.name }));

  async function remindAgain() {
    try {
      await unmute.mutateAsync({ resourceType, resourceId });
      toast.success(tHousekeeping("unmuted"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  async function stopKeeping(keepId: string) {
    try {
      await revoke.mutateAsync(keepId);
      toast.success(t("revoked"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  return (
    <HousekeepingNotice
      role="region"
      aria-label={t("title")}
      tone={keep || finding || pausing ? "warning" : "neutral"}
      icon={Activity}
      title={t("title")}
      actions={
        finding || pausing || keep ? (
          <>
            {review}
            {keep && (
              <Button
                variant="outline"
                size="sm"
                className="h-8"
                disabled={revoke.isPending}
                onClick={() => void stopKeeping(keep.id)}
              >
                {t("revoke")}
              </Button>
            )}
          </>
        ) : undefined
      }
    >
      {badges}
      <p>
        {usage.last_used_at === null
          ? t(copy.never, {
              since: usage.unused_since ? dateFormat.format(new Date(usage.unused_since)) : "—",
            })
          : t(reader === null ? copy.last : copy.lastBy, {
              when: timeAgo(usage.last_used_at, tTime, locale),
              name: reader ?? "",
            })}
      </p>
      {usage.chats_30d != null && (
        <p className="text-muted-foreground">{t("chats", { count: usage.chats_30d })}</p>
      )}
      {resourceType === "agent" && delegators.length > 0 && (
        <p className="text-muted-foreground">
          {t.rich("delegatedBy", { names: () => <AgentLinkList agents={delegators} /> })}
        </p>
      )}
      {usage.eval_suite && (
        <p className="text-muted-foreground">
          {t("checksAgent", {
            named: usage.dependants.length,
            name: usage.dependants[0]?.name ?? "",
          })}
        </p>
      )}
      {usage.eval_suite && (
        <p className="text-muted-foreground">
          {t("suiteRuns", { count: usage.eval_suite.runs_30d })} ·{" "}
          {t("scheduledAfterChange", {
            scheduled: usage.eval_suite.scheduled_30d,
            changed: usage.eval_suite.after_change_30d,
          })}
        </p>
      )}
      {usage.workflow && (
        <>
          <p className="text-muted-foreground">
            {t("workflowRuns", { count: usage.workflow.runs_30d })}
            {usage.workflow.last_trigger !== null && (
              <>
                {" "}
                ·{" "}
                {t("lastStartedBy", {
                  trigger: tWorkflows(`trigger.${usage.workflow.last_trigger}`),
                })}
              </>
            )}
          </p>
          <p className="text-muted-foreground">
            {usage.dependants.length + usage.hidden_dependants === 0
              ? t("usesNothing")
              : t("uses", {
                  names: usage.dependants.map((dependant) => dependant.name).join(", "),
                  hidden: usage.hidden_dependants,
                  named: usage.dependants.length,
                })}
          </p>
        </>
      )}
      {usage.syncs_30d !== null && (
        <p className="text-muted-foreground">
          {t("syncs", { count: usage.syncs_30d })} ·{" "}
          {t("searchDays", { count: usage.read_days_60d ?? 0 })}
        </p>
      )}
      {(searched || bound) && (
        <p className="text-muted-foreground">
          {usage.dependants.length + usage.hidden_dependants === 0
            ? t("noAgents")
            : t("agents", {
                names: usage.dependants.map((dependant) => dependant.name).join(", "),
                hidden: usage.hidden_dependants,
                named: usage.dependants.length,
              })}
        </p>
      )}
      {usage.mcp && (
        <>
          <p className="text-muted-foreground">
            {t("checks", { count: usage.mcp.checks_per_day })} ·{" "}
            {t("outageAlerts", { count: usage.mcp.outage_alerts_30d })}
          </p>
          {usage.mcp.routines + usage.mcp.watches + usage.mcp.workflows > 0 && (
            <p className="text-muted-foreground">
              {t("heldBy", {
                routines: usage.mcp.routines,
                watches: usage.mcp.watches,
                workflows: usage.mcp.workflows,
              })}
            </p>
          )}
        </>
      )}
      {usage.fires_30d !== null && (
        <p className="text-muted-foreground">
          {t("fires", { count: usage.fires_30d })}
          {usage.read_days_60d !== null && <> · {t("readDays", { count: usage.read_days_60d })}</>}
        </p>
      )}
      {usage.cost_30d_usd !== null && (
        <p className="text-muted-foreground">
          {Number(usage.cost_30d_usd) === 0
            ? t("noCost")
            : t("cost", { amount: money.format(usage.cost_30d_usd, locale) })}
        </p>
      )}
      {keep && (
        <p>
          {keep.expires_at === null
            ? t("keptForever")
            : t("kept", { until: dateFormat.format(new Date(keep.expires_at)) })}
        </p>
      )}
      {keep && <KeepDetail keep={keep} me={me} dateFormat={dateFormat} />}
      {usage.muted && (
        <div className="text-muted-foreground flex flex-wrap items-center gap-x-2">
          <span>{t("muted")}</span>
          <Button
            variant="link"
            size="sm"
            className="h-auto p-0"
            disabled={unmute.isPending}
            onClick={() => void remindAgain()}
          >
            {t("unmute")}
          </Button>
        </div>
      )}
    </HousekeepingNotice>
  );
}

/** Why the resource is kept, by whom and since when, and the note left for the next person. */
function KeepDetail({
  keep,
  me,
  dateFormat,
}: {
  keep: HousekeepingKeep;
  me: string | undefined;
  dateFormat: Intl.DateTimeFormat;
}) {
  const t = useTranslations("housekeeping.usage");
  const tReasons = useTranslations("housekeeping.keep.reasons");
  const values = {
    reason: tReasons(keep.reason),
    date: dateFormat.format(new Date(keep.created_at)),
  };
  let line;
  if (keep.decided_by_user_id !== null && keep.decided_by_user_id === me)
    line = t("keptByYou", values);
  else if (keep.decided_by_name) line = t("keptBy", { ...values, name: keep.decided_by_name });
  else line = t("keptOn", values);
  return (
    <>
      <p className="text-muted-foreground">{line}</p>
      {keep.note && <p className="text-muted-foreground italic">{keep.note}</p>}
    </>
  );
}
