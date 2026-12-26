"use client";

import { useState } from "react";
import { CalendarClock, ChevronRight, FlaskConical, MessageSquare, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import type { AgentDetail } from "@/types/agents";
import type { TriggerTemplate } from "@/types/trigger-templates";

/** Monday at 9:00, in the zone the routine form opens with. */
const MONDAYS = { schedule_kind: "cron", cron_expression: "0 9 * * 1" } as const;

/**
 * What to do with an agent that has just been published: let others use it, let it
 * run by itself, check its answers. Each opens the control that does it; one the
 * person may not use, or has already done, is left out.
 */
export function PublishedDialog({
  agent,
  version,
  onShare,
  onCheck,
  onChat,
  onClose,
}: {
  agent: AgentDetail;
  version: number;
  /** Absent for who may not share it. */
  onShare?: () => void;
  /** Absent for who may not run evals. */
  onCheck?: () => void;
  onChat: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("agents.published");
  const [scheduling, setScheduling] = useState(false);
  if (scheduling) {
    const template: TriggerTemplate = {
      key: `published-${agent.id}`,
      label: agent.name,
      description: "",
      prompt: "",
      trigger_type: "schedule",
      suggested_cadence: MONDAYS,
    };
    return (
      <TriggerFormDialog
        agentId={agent.id}
        open
        initialTemplate={template}
        onOpenChange={(open) => !open && onClose()}
      />
    );
  }
  const shared = agent.visibility === "org" || (agent.shared_user_count ?? 0) > 0;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <div className="flex items-center gap-3 text-start">
            <AgentAvatar
              agentId={agent.id}
              slug={agent.slug}
              hasAvatar={agent.has_avatar}
              colorSlot={agent.avatar_color}
              size="lg"
              alive
            />
            <div className="min-w-0 flex-1 max-sm:pe-9">
              <DialogTitle className="text-balance">{t("title", { name: agent.name })}</DialogTitle>
              <DialogDescription className="mt-1">
                {t(shared ? "leadShared" : "lead", { version })}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>
        <ul className="space-y-2">
          {onShare && (
            <Next
              icon={Users}
              title={t(shared ? "shareMore" : "share")}
              hint={t("shareHint")}
              onClick={onShare}
            />
          )}
          {agent.can_run && (
            <Next
              icon={CalendarClock}
              title={t("schedule")}
              hint={t("scheduleHint")}
              onClick={() => setScheduling(true)}
            />
          )}
          {onCheck && (
            <Next icon={FlaskConical} title={t("check")} hint={t("checkHint")} onClick={onCheck} />
          )}
        </ul>
        <DialogFooter className="sm:justify-between">
          <Button variant="secondary" onClick={onChat}>
            <MessageSquare aria-hidden />
            {t("chat")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("close")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Next({
  icon: Icon,
  title,
  hint,
  onClick,
}: {
  icon: LucideIcon;
  title: string;
  hint: string;
  onClick: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className="hover:border-foreground/25 hover:bg-muted/40 focus-visible:ring-ring flex w-full items-center gap-3 rounded-2xl border p-3 text-start transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
          <Icon className="size-4.5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-medium">{title}</span>
          <span className="text-muted-foreground block text-[13px]">{hint}</span>
        </span>
        <ChevronRight
          className="text-muted-foreground size-4 shrink-0 rtl:rotate-180"
          aria-hidden
        />
      </button>
    </li>
  );
}
