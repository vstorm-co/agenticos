"use client";

import { Fragment, type ReactNode } from "react";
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
import { announced, PlannedActionBadge, PlannedActionMenu } from "./planned-pause";
import { useStopKeeping } from "./stop-keeping";
import { StripCell, StripLine } from "./strip";

/** How the card words a use, by what using the resource means. */
interface UseCopy {
  /** No use since a date, which may be when uses began to be recorded. */
  never: string;
  /** No use at all since the resource was created. */
  neverEver: string;
  last: string;
  lastBy: string;
}

const READ_COPY: UseCopy = {
  never: "neverRead",
  neverEver: "neverReadEver",
  last: "lastRead",
  lastBy: "lastReadBy",
};
const USE_COPY: Partial<Record<HousekeepingResourceType, UseCopy>> = {
  knowledge_base: {
    never: "neverSearched",
    neverEver: "neverSearchedEver",
    last: "lastSearched",
    lastBy: "lastSearchedBy",
  },
  agent: { never: "neverRun", neverEver: "neverRunEver", last: "lastRun", lastBy: "lastRunBy" },
  skill: {
    never: "neverLoaded",
    neverEver: "neverLoadedEver",
    last: "lastLoaded",
    lastBy: "lastLoadedBy",
  },
  mcp_connection: {
    never: "neverCalled",
    neverEver: "neverCalledEver",
    last: "lastCalled",
    lastBy: "lastCalledBy",
  },
  channel_bot: {
    never: "neverMessaged",
    neverEver: "neverMessagedEver",
    last: "lastMessaged",
    lastBy: "lastMessaged",
  },
  eval_suite: {
    never: "neverChecked",
    neverEver: "neverCheckedEver",
    last: "lastChecked",
    lastBy: "lastChecked",
  },
  workflow: { never: "neverRun", neverEver: "neverRunEver", last: "lastRun", lastBy: "lastRun" },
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
  /** A pause housekeeping has planned and not yet made; null when there is none. */
  plannedPause?: PlannedPause | null;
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
  const confirmStop = useStopKeeping(async (kept) => {
    try {
      await revoke.mutateAsync(kept.id);
      toast.success(t("revoked"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  });
  const finding = reviewing?.finding;
  const pausing = reviewing?.plannedPause;
  const planned = announced(finding, pausing);
  const review = finding ? (
    <FindingActions finding={finding} actions={reviewing?.actions ?? []} plannedPause={pausing} />
  ) : (
    pausing && <PlannedActionMenu planned={pausing} onPauseNow={reviewing?.onPauseNow} />
  );
  const badges = finding && (
    <div className="flex flex-wrap items-center gap-2">
      <FindingBadge finding={finding} />
      {planned && <PlannedActionBadge planned={planned} resourceType={resourceType} />}
    </div>
  );
  const badge = finding && <FindingBadge finding={finding} />;
  // The suggestion and its menu stand without the usage: a failed read leaves them.
  if (!usage) {
    return finding || pausing ? (
      <StripCell
        summary={
          <StripLine icon={Activity} label={t("title")} text={t("title")} trailing={badge} />
        }
      >
        <HousekeepingNotice
          role="region"
          aria-label={t("title")}
          icon={Activity}
          title={t("title")}
          actions={review}
        >
          {badges}
        </HousekeepingNotice>
      </StripCell>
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

  const tone = keep || finding || pausing ? "warning" : "neutral";
  const lastUse =
    usage.last_used_at === null
      ? t(usage.never_used ? copy.neverEver : copy.never, {
          since: usage.unused_since ? dateFormat.format(new Date(usage.unused_since)) : "—",
        })
      : t(reader === null ? copy.last : copy.lastBy, {
          when: timeAgo(usage.last_used_at, tTime, locale),
          name: reader ?? "",
        });
  let spend = "none";
  if (usage.cost_30d_usd !== null)
    spend =
      Number(usage.cost_30d_usd) === 0
        ? t("noCost")
        : t("summaryCost", { amount: money.format(usage.cost_30d_usd, locale) });
  const summary = (
    <StripLine
      icon={Activity}
      tone={tone}
      label={t("title")}
      text={t("summary", { use: lastUse, spend })}
      trailing={badge}
    />
  );

  return (
    <StripCell summary={summary}>
      <HousekeepingNotice
        role="region"
        aria-label={t("title")}
        className="w-full"
        tone={tone}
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
                  onClick={() => confirmStop.request(keep)}
                >
                  {t("revoke")}
                </Button>
              )}
              {confirmStop.confirm}
            </>
          ) : undefined
        }
      >
        {badges}
        <Stats>
          {[
            <span key="use" className="text-foreground">
              {lastUse}
            </span>,
            usage.chats_30d != null && t("chats", { count: usage.chats_30d }),
            resourceType === "agent" &&
              delegators.length > 0 &&
              t.rich("delegatedBy", { names: () => <AgentLinkList agents={delegators} /> }),
            usage.eval_suite &&
              t("checksAgent", {
                named: usage.dependants.length,
                name: usage.dependants[0]?.name ?? "",
              }),
            usage.eval_suite && t("suiteRuns", { count: usage.eval_suite.runs_30d }),
            usage.eval_suite &&
              t("scheduledAfterChange", {
                scheduled: usage.eval_suite.scheduled_30d,
                changed: usage.eval_suite.after_change_30d,
              }),
            usage.workflow && t("workflowRuns", { count: usage.workflow.runs_30d }),
            usage.workflow &&
              usage.workflow.last_trigger !== null &&
              t("lastStartedBy", {
                trigger: tWorkflows(`trigger.${usage.workflow.last_trigger}`),
              }),
            usage.workflow &&
              (usage.dependants.length + usage.hidden_dependants === 0
                ? t("usesNothing")
                : t("uses", {
                    names: usage.dependants.map((dependant) => dependant.name).join(", "),
                    hidden: usage.hidden_dependants,
                    named: usage.dependants.length,
                  })),
            usage.syncs_30d !== null && t("syncs", { count: usage.syncs_30d }),
            usage.syncs_30d !== null && t("searchDays", { count: usage.read_days_60d ?? 0 }),
            (searched || bound) &&
              (usage.dependants.length + usage.hidden_dependants === 0
                ? t("noAgents")
                : t("agents", {
                    names: usage.dependants.map((dependant) => dependant.name).join(", "),
                    hidden: usage.hidden_dependants,
                    named: usage.dependants.length,
                  })),
            usage.mcp && t("checks", { count: usage.mcp.checks_per_day }),
            usage.mcp && t("outageAlerts", { count: usage.mcp.outage_alerts_30d }),
            usage.mcp &&
              usage.mcp.routines + usage.mcp.watches + usage.mcp.workflows > 0 &&
              t("heldBy", {
                routines: usage.mcp.routines,
                watches: usage.mcp.watches,
                workflows: usage.mcp.workflows,
              }),
            usage.fires_30d !== null && t("fires", { count: usage.fires_30d }),
            usage.fires_30d !== null &&
              usage.read_days_60d !== null &&
              t("readDays", { count: usage.read_days_60d }),
            usage.cost_30d_usd !== null &&
              (Number(usage.cost_30d_usd) === 0
                ? t("noCost")
                : t("cost", { amount: money.format(usage.cost_30d_usd, locale) })),
            usage.eval_cost_30d_usd != null &&
              Number(usage.eval_cost_30d_usd) > 0 &&
              t("evalCost", { amount: money.format(usage.eval_cost_30d_usd, locale) }),
          ]}
        </Stats>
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
    </StripCell>
  );
}

/** What the card reports, on one line that wraps between items, never inside one. */
function Stats({ children }: { children: ReactNode[] }) {
  const items = children.filter((item) => item !== false && item != null && item !== "");
  return (
    <p className="text-muted-foreground flex flex-wrap gap-x-1.5">
      {items.map((item, index) => (
        <Fragment key={index}>
          {index > 0 && <span aria-hidden>·</span>}
          <span>{item}</span>
        </Fragment>
      ))}
    </p>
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
