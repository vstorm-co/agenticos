"use client";

import { Skeleton } from "@/components/ui/skeleton";
import type { ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { InboxCards } from "@/components/inbox/inbox-cards";
import { useStackedWorkflowQuestions } from "@/components/inbox/workflow-questions-waiting";
import { FinishedCard, WorkingCard } from "@/components/work/work-cards";
import { useAgents, usePermissions } from "@/hooks";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useUsageStats } from "@/hooks/use-usage-stats";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { ROUTES } from "@/lib/constants";
import type { Period } from "@/lib/dashboard/period";
import { isRunnable } from "@/lib/explore";
import { Perm } from "@/types/permissions";

import { DayPanel } from "./day-panel";
import { PeriodFigures } from "./period-figures";

const WAITING_SHOWN = 3;
const FINISHED_SHOWN = 4;
const AGENTS_SHOWN = 8;

/**
 * The person's own Overview: what waits for their answer, how their agents did,
 * what those are doing now and what they finished, with the day beside it.
 *
 * A part with nothing in it is left out rather than drawn empty.
 */
export function MyDay({
  period,
  onPeriodChange,
}: {
  period: Period;
  onPeriodChange: (period: Period) => void;
}) {
  const { can } = usePermissions();
  const runs = can(Perm.agentsRun);
  return (
    <div className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_auto]">
      <div className="flex min-w-0 flex-col gap-6">
        <Waiting />
        {runs && <PeriodFigures period={period} onPeriodChange={onPeriodChange} />}
        {runs && <Work />}
        <MyAgents period={period} />
      </div>
      <DayPanel />
    </div>
  );
}

function Section({
  title,
  count,
  href,
  action,
  children,
}: {
  title: string;
  count?: number;
  href?: string;
  action?: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="min-w-0 space-y-3">
      <div className="flex min-h-8 items-center gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {count !== undefined && (
          <span className="text-muted-foreground text-sm tabular-nums">{count}</span>
        )}
        {href && (
          <Link
            href={href}
            className="text-muted-foreground hover:text-foreground touch:min-h-11 ms-auto inline-flex items-center text-sm"
          >
            {action}
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

/** The first things somebody or something stands still for; the Inbox holds the rest. */
function Waiting() {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const pending = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const asked = useWaitingWorkflowQuestions();
  const proposed = useSuggestions(can(Perm.agentsRun));
  const workflowQuestions = useStackedWorkflowQuestions(asked.items);
  const count = pending.count + questions.count + asked.count + proposed.suggestions.length;
  if (count === 0) {
    const reading =
      pending.isLoading || questions.isLoading || asked.isLoading || proposed.isLoading;
    return reading ? <WaitingLoading /> : null;
  }
  return (
    <Section title={t("waiting")} count={count} href={ROUTES.INBOX} action={t("openInbox")}>
      <InboxCards
        grid
        limit={WAITING_SHOWN}
        inbox={{
          questions: questions.items,
          workflowQuestions,
          steps: pending.steps,
          tools: pending.tools,
          suggestions: proposed.suggestions,
          setup: [],
        }}
      />
    </Section>
  );
}

/** Requests in the size the Inbox's cards take, so the figures under them stay put. */
function WaitingLoading() {
  const t = useTranslations("states");
  return (
    <div role="status" aria-busy="true" aria-label={t("loading")} className="space-y-3">
      <div aria-hidden="true" className="flex h-8 items-center">
        <Skeleton className="h-4 w-28" />
      </div>
      <div aria-hidden="true" className="grid gap-3 sm:grid-cols-2">
        {[0, 1].map((card) => (
          <div key={card} className="bg-card flex h-60 flex-col gap-4 rounded-2xl border p-4">
            <div className="flex items-center gap-3">
              <Skeleton className="size-8 rounded-full" />
              <Skeleton className="h-3.5 w-32" />
            </div>
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-3.5 w-1/2" />
            <div className="mt-auto grid grid-cols-2 gap-2">
              <Skeleton className="h-9 rounded-lg" />
              <Skeleton className="h-9 rounded-lg" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The whole view before anybody knows whose arrangement it is. */
export function MyDayLoading() {
  return (
    <div className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_auto]">
      <div className="flex min-w-0 flex-col gap-6">
        <WaitingLoading />
        <Skeleton className="h-60 rounded-2xl" />
      </div>
      <div
        aria-hidden="true"
        className="flex flex-col gap-5 max-xl:hidden xl:w-72 xl:border-s xl:ps-6"
      >
        <Skeleton className="my-2 h-4 w-20" />
        {[0, 1, 2, 3, 4].map((task) => (
          <Skeleton key={task} className="h-9 w-full rounded-lg" />
        ))}
      </div>
    </div>
  );
}

function Work() {
  const t = useTranslations("dashboard.myDay");
  const { data, stop } = useConversationTasks(null);
  const working = data?.filter(taskIsActive) ?? [];
  const finished = data?.filter((task) => task.status === "completed") ?? [];
  return (
    <>
      {working.length > 0 && (
        <Section title={t("working")} count={working.length} href={ROUTES.WORK} action={t("all")}>
          <ul className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-3">
            {working.slice(0, WAITING_SHOWN).map((task) => (
              <li key={task.id} className="grid">
                <WorkingCard
                  task={task}
                  stopping={stop.isPending}
                  onStop={() => stop.mutate(task.id)}
                />
              </li>
            ))}
          </ul>
        </Section>
      )}
      {finished.length > 0 && (
        <Section title={t("finished")} href={`${ROUTES.WORK}?view=history`} action={t("all")}>
          <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {finished.slice(0, FINISHED_SHOWN).map((task) => (
              <li key={task.id} className="min-w-0">
                <FinishedCard task={task} />
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

/**
 * The agents the person may talk to, the ones they use most first. Somebody who
 * may only read them gets the published ones, opening on their own page.
 */
function MyAgents({ period }: { period: Period }) {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const talks = can(Perm.agentsRun);
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const { usage } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own", enabled: talks },
  );
  const runs = new Map(usage?.by_agent?.map((row) => [row.agent_id, row.runs]));
  const mine = agents
    .filter(talks ? isRunnable : (agent) => agent.status === "published")
    .sort((a, b) => (runs.get(b.id) ?? 0) - (runs.get(a.id) ?? 0));
  if (mine.length === 0) return null;
  return (
    <Section
      title={t("agents")}
      count={mine.length}
      href={talks ? ROUTES.EXPLORE : ROUTES.AGENTS}
      action={t("all")}
    >
      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {mine.slice(0, AGENTS_SHOWN).map((agent) => (
          <li key={agent.id} className="min-w-0">
            <Link
              href={talks ? `${ROUTES.CHAT}?with=${agent.id}` : ROUTES.AGENT_DETAIL(agent.id)}
              className="bg-card hover:border-foreground/25 focus-visible:ring-ring flex h-full items-center gap-3 rounded-2xl border p-3 transition-colors outline-none focus-visible:ring-2"
            >
              <AgentAvatar
                agentId={agent.id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="md"
              />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{agent.name}</span>
                <span className="text-muted-foreground block truncate text-xs">
                  {talks ? t("runs", { count: runs.get(agent.id) ?? 0 }) : agent.description}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}
