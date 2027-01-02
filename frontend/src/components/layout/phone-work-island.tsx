"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { AgentFace } from "@/components/dashboard/agent-face";
import { clock } from "@/components/chat/dictation-bar";
import { Button, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { useSecondClock } from "@/components/voice/voice-call-bar";
import { usePermissions } from "@/hooks/use-permissions";
import { useAgents } from "@/hooks/use-agents";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useRuns } from "@/hooks/use-runs";
import { useAuthStore } from "@/stores";
import { useWorkingStore } from "@/stores/working-store";
import { stripLocale } from "@/lib/active-route";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import type { AgentRun } from "@/types/runs";

const REFRESH_MS = 5000;

/**
 * The answer somebody left being written, in the middle of the phone's top bar:
 * the agent's face and how long it has been at it, and on a tap which agent it
 * is and the way back to the chat.
 *
 * It asks only after a turn started in this tab, and stops asking once none is
 * left, so a page opened to read something costs no requests.
 */
export function PhoneWorkIsland() {
  const phone = usePhoneLayout();
  const page = stripLocale(usePathname());
  // The chat shows the answer itself, and draws its own top.
  const elsewhere = phone && page !== ROUTES.CHAT && page !== ROUTES.ROOM;
  const user = useAuthStore((state) => state.user?.id);
  const { can } = usePermissions();
  const started = useWorkingStore((state) => Object.keys(state.since).length > 0);
  const [following, setFollowing] = useState(started);
  if (started && !following) setFollowing(true);
  const enabled = elsewhere && following && user !== undefined && can(Perm.runsView);
  const { runs, isLoading } = useRuns(undefined, {
    userId: user,
    statuses: ["running", "awaiting_answer", "awaiting_approval"],
    enabled,
    refetchIntervalMs: REFRESH_MS,
  });
  const mine = enabled ? runs.filter((run) => run.conversation_id !== null) : [];
  if (enabled && !started && !isLoading && mine.length === 0) setFollowing(false);
  const run = mine[0];
  return run ? <Island run={run} others={mine.length - 1} /> : null;
}

function Island({ run, others }: { run: AgentRun; others: number }) {
  const t = useTranslations("nav.island");
  const { agents } = useAgents();
  const name = agents.find((agent) => agent.id === run.agent_id)?.name ?? t("agent");
  const now = useSecondClock(true);
  const waits = run.status !== "running";
  const said = waits ? t("waits") : t("works");
  const time = clock((now - (run.started_at === null ? now : Date.parse(run.started_at))) / 1000);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-work-island
          aria-label={`${name}: ${said}`}
          className="work-island bg-foreground text-background phone-press fixed inset-x-0 top-[calc(var(--shell-inset-top,0px)+0.375rem)] z-50 mx-auto flex h-9 w-fit items-center gap-2 rounded-full ps-1.5 pe-3.5 text-sm font-medium shadow-lg"
        >
          <AgentFace
            agentId={run.agent_id}
            className="size-6"
            mood={waits ? "waiting" : "working"}
          />
          <span aria-hidden className="tabular-nums">
            {waits ? said : time}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="center" className="w-[calc(100vw-1.5rem)] rounded-3xl p-4">
        <div className="flex items-center gap-3">
          <AgentFace
            agentId={run.agent_id}
            className="size-12"
            mood={waits ? "waiting" : "working"}
          />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-semibold">{name}</span>
            <span className="text-muted-foreground block text-sm">
              {others > 0 ? t("andMore", { said, count: others }) : said}
            </span>
          </span>
          <span className="text-muted-foreground text-sm tabular-nums">{time}</span>
        </div>
        <Button asChild className="mt-4 h-11 w-full rounded-full">
          <Link href={`${ROUTES.CHAT}?id=${run.conversation_id}`}>{t("open")}</Link>
        </Button>
      </PopoverContent>
    </Popover>
  );
}
