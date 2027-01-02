"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { Gauge } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { AnimatedAmount, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { useChatCostsVisible } from "@/components/settings/console-experience-provider";
import { cn } from "@/lib/utils";
import type { ConversationWorkspace } from "@/lib/conversation-workspace-api";
import type { ConversationCost, TurnUsage } from "@/types";

interface UsageMeterProps {
  /** This conversation has not sent a first message yet. */
  beforeFirstMessage?: boolean;
  /** Keep numeric readings in the popover rather than beside the context ring. */
  iconOnly?: boolean;
  /** The last turn's usage, or `null` before one has been measured. */
  usage: TurnUsage | null;
  /**
   * What the whole thread has cost, from the server rather than from the page.
   *
   * What one *answer* cost is drawn under that answer by `MessageCost`; this is
   * the thread. Summed server-side because the transcript is paged: adding up
   * what is on screen would answer "the first hundred turns" under a label that
   * says otherwise.
   */
  total?: ConversationCost | null;
  /**
   * The workspace as it stands *now*, which is not what a turn cost.
   *
   * Two sources for one reading, on purpose. A live turn reports the workspace it
   * just used, including a container's resident memory - which only its host can
   * answer. A conversation somebody has just *opened* has no turn to report
   * anything, and the listing answers it for a stored workspace at no extra cost,
   * because the panel beside the transcript has already asked.
   */
  workspace?: ConversationWorkspace | null;
  /**
   * How many tokens the model selected *now* accepts, or `null` if nobody knows.
   *
   * The denominator of the context share, and it deliberately does not travel
   * with the reading: how much history there is survives a model change, what
   * share of a window that is does not. Null draws no share at all - a share
   * against an assumed window is a guess presented as a measurement.
   */
  contextWindow?: number | null;
}

/** The share of a budget or a workspace from which it is a warning. */
const ALERT = 80;
/** The context share from which it is a warning; the window fails harder. */
const CONTEXT_ALERT = 75;
/** Where every one of them turns from a warning into an emergency. */
const CRITICAL = 90;

type Level = "calm" | "warning" | "critical";

/** A translator, which the helpers below need because their answers are read. */
type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * What this conversation is using, as one icon beside the send button.
 *
 * Four readings - the context share, the money, the budgets, the workspace -
 * used to be a line of their own under the composer, and a line of numbers is a
 * line everybody has to read past on every message to find out that nothing is
 * wrong. They are one control now: a ring that closes with the context window,
 * because that is the ceiling a turn hits without warning, and turns amber or
 * red when *any* of the readings is near its limit. The numbers are one click
 * away, all of them, with the room to say what each one is a share of.
 *
 * Each reading renders itself or nothing, and nothing is drawn as zeroes: "0
 * tokens" under a conversation that has not run anything is a claim. With no
 * reading at all there is no icon either.
 */
export function UsageMeter({
  iconOnly = false,
  beforeFirstMessage = false,
  ...props
}: UsageMeterProps) {
  const t = useTranslations("chat.usage");
  const controls = useTranslations("chat.controls");
  const readings = useUsageReadings(props);
  const { context, contextLevel, otherLevel, level } = readings;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={beforeFirstMessage}
          aria-label={level === "calm" ? t("label") : t("labelNearLimit")}
          title={
            beforeFirstMessage
              ? controls("afterFirstMessage")
              : level === "calm"
                ? t("label")
                : t("labelNearLimit")
          }
          className={cn(
            "hover:bg-foreground/[0.06] relative inline-flex h-9 min-w-9 shrink-0 items-center justify-center gap-2 rounded-lg px-2 transition-colors disabled:cursor-not-allowed disabled:opacity-35",
            // The ring and its share are the context's own colour: a budget near
            // its limit painted "0.9%" amber, which reads as the context being
            // nearly full. Another reading near its limit is the dot instead.
            TONE[context === null ? level : contextLevel],
          )}
        >
          {context !== null && otherLevel !== "calm" && (
            <span
              data-testid="other-limit"
              aria-hidden
              className={cn(
                "absolute top-1.5 right-1 h-1.5 w-1.5 rounded-full",
                otherLevel === "critical" ? "bg-destructive" : "bg-warning",
              )}
            />
          )}
          {context === null ? (
            <Gauge className="h-4 w-4" aria-hidden />
          ) : (
            <>
              <ContextRing percent={context.percent} />
              {/* The share at a glance; what it is a share of is in the popover. */}
              {!iconOnly && (
                <span className="text-xs tabular-nums">
                  {t("percent", { percent: share(context.percent) })}
                </span>
              )}
            </>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        sideOffset={8}
        aria-label={t("label")}
        className="border-border bg-popover max-h-[var(--radix-popover-content-available-height)] w-[min(21rem,calc(100vw-1.5rem))] overflow-y-auto overscroll-contain rounded-2xl border p-3 shadow-md"
      >
        <h2 className="text-muted-foreground mb-2 px-2 text-xs font-medium">{t("label")}</h2>
        <UsageReadings readings={readings} />
      </PopoverContent>
    </Popover>
  );
}

/** What a conversation is using, and how near the nearest reading is to its limit. */
export function useUsageReadings({
  usage,
  workspace = null,
  total = null,
  contextWindow = null,
}: Pick<UsageMeterProps, "usage" | "workspace" | "total" | "contextWindow">) {
  const t = useTranslations("chat.usage");
  const costsVisible = useChatCostsVisible();
  const visibleTotal = costsVisible && total?.cost_usd != null ? total : null;
  const context = contextOf(usage, contextWindow);
  const fill = usage === null ? null : fillOf(usage, workspace, t);
  const agentShare = costsVisible ? (usage?.agent_budget_percent ?? null) : null;
  const orgShare = costsVisible ? (usage?.budget_percent ?? null) : null;
  // Always there, a new chat included: before the first reply it says what it will show.
  const empty =
    context === null &&
    visibleTotal === null &&
    fill === null &&
    agentShare === null &&
    orgShare === null;
  const contextLevel = levelOf(context?.percent ?? null, CONTEXT_ALERT);
  const otherLevel = worst([
    levelOf(agentShare, ALERT),
    levelOf(orgShare, ALERT),
    levelOf(fill?.percent ?? null, ALERT),
  ]);
  return {
    context,
    visibleTotal,
    fill,
    agentShare,
    orgShare,
    empty,
    contextLevel,
    otherLevel,
    level: worst([contextLevel, otherLevel]),
  };
}

export type UsageReadingsState = ReturnType<typeof useUsageReadings>;

/** Every reading a conversation has, each with what it is a share of. */
export function UsageReadings({ readings }: { readings: UsageReadingsState }) {
  const t = useTranslations("chat.usage");
  const { context, visibleTotal, agentShare, orgShare, fill, empty } = readings;
  return (
    <>
      {empty && <p className="text-muted-foreground px-2 py-1.5 text-xs">{t("empty")}</p>}
      <dl className="text-xs">
        {context !== null && (
          <Reading
            label={t("context")}
            value={t("percent", { percent: share(context.percent) })}
            detail={t("contextOf", { used: context.used, window: context.window })}
            level={levelOf(context.percent, CONTEXT_ALERT)}
          />
        )}
        {visibleTotal !== null && <SpendReading total={visibleTotal} />}
        {agentShare !== null && (
          <Reading
            label={t("agentBudget")}
            value={t("monthShare", { percent: agentShare })}
            detail={t("agentBudgetDetail")}
            level={levelOf(agentShare, ALERT)}
          />
        )}
        {orgShare !== null && (
          <Reading
            label={t("orgBudget")}
            value={t("monthShare", { percent: orgShare })}
            detail={t("orgBudgetDetail")}
            level={levelOf(orgShare, ALERT)}
          />
        )}
        {fill !== null && <WorkspaceReading fill={fill} />}
      </dl>
    </>
  );
}

/**
 * The readings in a few characters, for the closed row of the chat's menu:
 * how full the context is and what the conversation has cost, when costs show.
 */
export function UsageSummary({ readings }: { readings: UsageReadingsState }) {
  const t = useTranslations("chat.usage");
  const money = useMoney();
  const locale = useLocale();
  const { context, visibleTotal } = readings;
  const parts: string[] = [];
  if (context !== null)
    parts.push(`${t("context")} ${t("percent", { percent: share(context.percent) })}`);
  if (visibleTotal !== null) {
    const cost = money.amount(visibleTotal.cost_usd) ?? 0;
    const decimals = cost === 0 || Math.abs(cost) >= 0.01 ? 2 : 4;
    parts.push(money.format(visibleTotal.cost_usd, locale, decimals));
  }
  if (parts.length === 0) return null;
  // i18n-exempt: a separator between two figures, not copy.
  return <>{parts.join(" · ")}</>;
}

const RING_TONE: Record<Level, string> = {
  calm: "text-muted-foreground",
  warning: "text-warning",
  critical: "text-destructive",
};

/**
 * How full the context window is, as a ring round the send button.
 *
 * Nothing before there is a context share to draw, unless another reading is
 * near its limit: then the whole ring takes that reading's colour, and the
 * numbers are in the chat's menu.
 */
export function UsageRing({ readings }: { readings: UsageReadingsState }) {
  const { context, level } = readings;
  if (context === null && level === "calm") return null;
  const filled = context === null ? 100 : Math.min(100, context.percent);
  return (
    <svg
      viewBox="0 0 44 44"
      aria-hidden
      data-testid="usage-ring"
      className={cn(
        "chat-usage-ring pointer-events-none absolute -inset-1 -rotate-90",
        RING_TONE[level],
      )}
    >
      <circle
        cx="22"
        cy="22"
        r="21"
        fill="none"
        stroke="currentColor"
        strokeOpacity={0.18}
        strokeWidth={1.5}
      />
      <circle
        cx="22"
        cy="22"
        r="21"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.5}
        strokeLinecap="round"
        pathLength={100}
        strokeDasharray={`${filled.toFixed(2)} 100`}
      />
    </svg>
  );
}

/** A reading's colour, from the same three levels the icon uses. */
const TONE: Record<Level, string> = {
  calm: "text-muted-foreground hover:text-foreground",
  warning: "text-warning",
  critical: "text-destructive",
};

function levelOf(percent: number | null, alert: number): Level {
  if (percent === null) return "calm";
  if (percent >= CRITICAL) return "critical";
  return percent >= alert ? "warning" : "calm";
}

function worst(levels: Level[]): Level {
  if (levels.includes("critical")) return "critical";
  return levels.includes("warning") ? "warning" : "calm";
}

/**
 * How full the model's context window was on the last request, or `null`.
 *
 * It measures **what went out**, which is why it falls when compaction works: the
 * count is taken after the strategies have edited the history. The window comes
 * from the model selected now - a 500,000-token history is 50% of a 1M-context
 * model and 390% of a 128K one, and the second is a request the provider refuses.
 */
function contextOf(
  usage: TurnUsage | null,
  window: number | null,
): { percent: number; used: number; window: number } | null {
  const context = usage?.context ?? null;
  if (context === null || window === null || window <= 0) return null;
  const used = context.used_tokens;
  return { percent: (used * 100) / window, used, window };
}

/** The ring's radius and its length, on a 16-unit box with a 2-unit stroke. */
const RING_RADIUS = 6;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

/**
 * How full the context window is, as a thin ring that closes as it fills.
 *
 * A ring rather than the filled disc this was: a small grey disc read as a dot,
 * and nobody took a dot for a gauge. A bare arc beside a send button looks like a
 * loading spinner, which is why the disc came first - so this one runs on a full
 * faint track and has its share written beside it, which no spinner does. Closed
 * past the window, where the share says by how much.
 */
function ContextRing({ percent }: { percent: number }) {
  const filled = (Math.min(100, percent) / 100) * RING_LENGTH;
  return (
    <svg viewBox="0 0 16 16" className="h-4 w-4 -rotate-90" aria-hidden>
      <circle
        cx="8"
        cy="8"
        r={RING_RADIUS}
        fill="none"
        stroke="currentColor"
        strokeOpacity={0.2}
        strokeWidth={2}
      />
      <circle
        data-testid="context-fill"
        cx="8"
        cy="8"
        r={RING_RADIUS}
        fill="none"
        stroke="currentColor"
        strokeWidth={2}
        strokeLinecap="round"
        strokeDasharray={`${filled.toFixed(3)} ${RING_LENGTH.toFixed(3)}`}
      />
    </svg>
  );
}

/** One row of the popover: what it is, its value, and what the value is a share of. */
function Reading({
  label,
  value,
  detail,
  level = "calm",
  children,
}: {
  label: string;
  value: ReactNode;
  detail: string;
  level?: Level;
  children?: ReactNode;
}) {
  return (
    <div className="rounded-lg px-3 py-2">
      <div className="flex items-baseline justify-between gap-3">
        <dt className="text-muted-foreground">{label}</dt>
        <dd
          className={cn(
            "text-foreground font-medium tabular-nums",
            level === "warning" && "text-warning",
            level === "critical" && "text-destructive-ink",
          )}
        >
          {value}
        </dd>
      </div>
      {children}
      <p className="text-muted-foreground mt-0.5 leading-snug">{detail}</p>
    </div>
  );
}

/**
 * What the conversation has cost.
 *
 * **Money only - the token count is the detail line.** Two counts of tokens can
 * never agree: a conversation whose context peaked at 3,868 had been billed
 * 7,747, because the input is re-sent and re-paid for on every turn.
 *
 * Prefixed `≥` when any turn in it reached a model with no price entry: one
 * unpriced request makes the whole total a floor.
 *
 * **Cents, until there are none.** Two decimals from a cent upwards; below one,
 * two would print `$0.00` under a conversation that did cost something, so a
 * sub-cent total keeps four.
 */
function SpendReading({ total }: { total: ConversationCost }) {
  const t = useTranslations("chat.usage");
  const money = useMoney();
  const locale = useLocale();
  const partial = total.cost_is_partial === true;
  const cost = money.amount(total.cost_usd) ?? 0;
  const decimals = cost === 0 || Math.abs(cost) >= 0.01 ? 2 : 4;
  const values = { cost: money.format(total.cost_usd, locale, decimals) };
  const detail = { input: total.input_tokens, output: total.output_tokens };

  return (
    <Reading
      label={t("conversation")}
      value={
        <>
          {/* The `≥` stays outside the counter and outside the catalog: it is a
              glyph, and inside `AnimatedAmount` it would roll as though it were
              a digit. The counter is handed the whole sentence as its label. */}
          {partial ? (
            // i18n-exempt: a mathematical sign, not copy - the sentence it opens
            // is `threadTotalPartial`, which is what this counter announces.
            <span aria-hidden>≥ </span>
          ) : null}
          <AnimatedAmount
            value={total.cost_usd}
            decimals={decimals}
            label={partial ? t("threadTotalPartial", values) : t("threadTotal", values)}
          />
        </>
      }
      detail={partial ? t("threadTotalPartialDetail", detail) : t("threadTotalDetail", detail)}
    />
  );
}

/**
 * How full the scratch space is, with a bar because the number alone is easy to miss.
 *
 * A stored workspace that fills up starts *refusing writes*, and the agent reports
 * that as a tool error in the middle of doing something rather than as "you are
 * out of room".
 */
function WorkspaceReading({ fill }: { fill: Fill }) {
  const t = useTranslations("chat.usage");
  const label = fill.kind === "memory" ? t("sandboxMemory") : t("workspace");
  // Under one per cent the amount says more than the share does - see `Fill.used`.
  const shown =
    fill.percent !== null && (fill.percent >= 1 || fill.used === null) ? fill.percent : null;
  const value =
    shown !== null
      ? t("percent", { percent: shown })
      : fill.percent === null
        ? t("inUse")
        : fill.used;
  const level = levelOf(fill.percent, ALERT);

  return (
    <Reading label={label} value={value} detail={fill.detail} level={level}>
      {shown !== null && (
        <span
          className="bg-muted mt-1.5 block h-1 w-full overflow-hidden rounded-full"
          role="progressbar"
          aria-valuenow={shown}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={t("workspaceUsed")}
        >
          <span
            className={cn(
              "block h-full rounded-full",
              level === "critical"
                ? "bg-destructive"
                : level === "warning"
                  ? "bg-warning"
                  : "bg-foreground/40",
            )}
            style={{ width: `${Math.min(100, shown)}%` }}
          />
        </span>
      )}
    </Reading>
  );
}

interface Fill {
  percent: number | null;
  /**
   * What is actually in use, formatted, for when the share says nothing.
   *
   * A container with a 2 GiB ceiling holding 760 KiB is 0.036% full, which the
   * server rounds to `0` - a gauge that reads the same on every ordinary turn.
   * Under one per cent the amount is the honest thing to print.
   */
  used: string | null;
  detail: string;
  /**
   * Which ceiling this is a share of: a container's resident **memory** against
   * the ceiling its host set, or a stored workspace's bytes against a cap this
   * platform holds (#1039).
   */
  kind: "memory" | "stored";
}

/** How full the workspace is, from whichever source can say. */
function fillOf(
  usage: TurnUsage,
  workspace: ConversationWorkspace | null,
  t: Translate,
): Fill | null {
  const sandbox = usage.sandbox;
  if (sandbox !== null)
    return {
      percent: sandbox.percent,
      used: usedOf(sandbox),
      detail: reportedDetail(sandbox, t),
      // Bytes first, matching `SandboxUsage.percent` on the server: whichever
      // pair it measured is the pair this describes.
      kind: sandbox.bytes_used !== null && sandbox.bytes_limit !== null ? "stored" : "memory",
    };
  // No turn has reported one - a reopened conversation. A stored workspace can still
  // be measured from the listing; a container cannot, and "in use" would claim a
  // sandbox is running when the last one may have been reaped weeks ago.
  if (workspace === null || workspace.backend !== "state" || workspace.bytes_limit === null)
    return null;
  return {
    percent: Math.round((workspace.bytes_total * 100) / workspace.bytes_limit),
    used: size(workspace.bytes_total),
    detail: t("storedOf", {
      used: size(workspace.bytes_total),
      limit: size(workspace.bytes_limit),
    }),
    kind: "stored",
  };
}

/**
 * The share, at a precision that still moves when the window is barely touched.
 *
 * A whole number is right at 75% and useless at 0.4%: a first turn is a few
 * hundred tokens against hundreds of thousands, and rounding that to `0` reads as
 * "nothing was measured" rather than as "barely touched".
 */
function share(percent: number): string {
  if (percent >= 10) return String(Math.round(percent));
  if (percent >= 1) return percent.toFixed(1);
  return percent.toFixed(2);
}

/** Bytes as a person reads them. */
function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KiB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
  // A 2 GiB ceiling printed as `2048.0 MiB` reads like a quota for a whole
  // installation rather than one container's limit.
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GiB`;
}

/** How much is in use, formatted, whichever pair the backend reported. */
function usedOf(sandbox: NonNullable<TurnUsage["sandbox"]>): string | null {
  if (sandbox.bytes_used !== null) return size(sandbox.bytes_used);
  if (sandbox.memory_bytes !== null) return size(sandbox.memory_bytes);
  return null;
}

/** What the workspace reading is measuring, and how much of it is gone. */
function reportedDetail(sandbox: NonNullable<TurnUsage["sandbox"]>, t: Translate): string {
  if (sandbox.bytes_used !== null && sandbox.bytes_limit !== null)
    return t("storedOf", { used: size(sandbox.bytes_used), limit: size(sandbox.bytes_limit) });
  if (sandbox.memory_bytes !== null && sandbox.memory_limit_bytes !== null)
    return t("inContainer", {
      used: size(sandbox.memory_bytes),
      limit: size(sandbox.memory_limit_bytes),
    });
  return t("unmeasured");
}
