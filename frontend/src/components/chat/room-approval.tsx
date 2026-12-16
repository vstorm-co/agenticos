"use client";

import { Check, X } from "lucide-react";
import { useTranslations } from "next-intl";

import type { ActionRequest, Decision, PendingApproval, RoomDecision } from "@/types";

import { ToolApprovalDialog } from "./tool-approval-dialog";

interface RoomApprovalProps {
  /** What the run under this message still waits on, as this reader may answer it. */
  approval?: PendingApproval | null;
  /** The last answer the room was told of for this run. */
  decision?: RoomDecision;
  onDecisions: (decisions: Decision[], requests?: ActionRequest[]) => void;
  mayRemember?: boolean;
  disabled?: boolean;
}

/**
 * An agent's waiting call in a room, under the agent's message rather than over
 * the composer (#3902). Everybody in the room reads it; the card itself offers
 * an answer only to whoever may give one. Once somebody answers, the room is
 * told, and the card becomes the line saying what was answered and by whom.
 */
export function RoomApproval({
  approval,
  decision,
  onDecisions,
  mayRemember = false,
  disabled = false,
}: RoomApprovalProps) {
  const t = useTranslations("chat.room");
  if (approval) {
    return (
      // Under the message's words, beside its author's face, as a room sets it.
      <div data-room-approval className="max-w-2xl pb-3 pl-11">
        <ToolApprovalDialog
          savedDecisions={approval.savedDecisions}
          actionRequests={approval.actionRequests}
          reviewConfigs={approval.reviewConfigs}
          onDecisions={onDecisions}
          mayRemember={mayRemember}
          disabled={disabled}
        />
      </div>
    );
  }
  if (!decision) return null;
  const said = {
    named: decision.decidedBy ? "yes" : "no",
    name: decision.decidedBy?.name ?? "",
  };
  const Icon = decision.status === "approved" ? Check : X;
  return (
    <p
      data-room-decision={decision.status}
      className="text-muted-foreground flex items-center gap-1.5 pb-3 pl-11 text-xs"
    >
      <Icon className="size-3.5" aria-hidden />
      {decision.status === "approved" ? t("approved", said) : t("rejected", said)}
    </p>
  );
}
