"use client";

import { useState, type ReactNode } from "react";
import { Bot, CalendarClock } from "lucide-react";
import { useTranslations } from "next-intl";

import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { usePermissions } from "@/hooks/use-permissions";
import type { TriggerTemplate } from "@/types/trigger-templates";
import { Perm } from "@/types/permissions";

import type { MessageAction } from "./message-action";

/** Weekly on Monday at 8:00 UTC - a cadence to change, not to keep. */
const WEEKLY = { schedule_kind: "cron", cron_expression: "0 8 * * 1" } as const;

interface TurnShortcutsInput {
  /** What the person asked, which the routine or the agent is made from. */
  request: string;
  /** The agent that answered it, which a routine runs by default. */
  agentId: string | null;
}

/**
 * Two ways to keep a request that worked (#2301): run it on a schedule, or hand
 * it to AgenticOS to make an agent of. On the person's own message, because that
 * is the request - the answer is what it produced. The schedule's dialog comes
 * back beside the actions, for the caller to keep mounted outside its menu.
 */
export function useTurnShortcuts(input: TurnShortcutsInput | null): {
  actions: MessageAction[];
  dialog: ReactNode;
} {
  const t = useTranslations("chat.extras");
  const { can } = usePermissions();
  const ask = useAskAgenticOS();
  const [scheduling, setScheduling] = useState(false);
  if (input === null) return { actions: [], dialog: null };
  const { request, agentId } = input;
  const template: TriggerTemplate = {
    key: "from-chat",
    label: t("routineFromChat"),
    description: "",
    prompt: request,
    trigger_type: "schedule",
    suggested_cadence: WEEKLY,
  };
  // An agent the reader could never publish is not one to hand them, and asking
  // AgenticOS for one is a chat they have to be allowed to start.
  const builds = can(Perm.agentsRun) && can(Perm.agentsEdit) && can(Perm.agentsPublish);
  const actions: MessageAction[] = [];
  if (can(Perm.agentsRun)) {
    actions.push({
      id: "schedule",
      label: t("runOnSchedule"),
      icon: CalendarClock,
      onSelect: () => setScheduling(true),
    });
  }
  if (builds) {
    actions.push({
      id: "agent",
      label: t("makeAgent"),
      icon: Bot,
      onSelect: () => ask(t("makeAgentAsk", { request })),
    });
  }
  return {
    actions,
    dialog: scheduling ? (
      <TriggerFormDialog
        agentId={agentId}
        open={scheduling}
        onOpenChange={setScheduling}
        initialTemplate={template}
      />
    ) : null,
  };
}
