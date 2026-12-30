"use client";

import { Check, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState, type ComponentProps } from "react";

import { useActionPhrase } from "@/hooks/use-approval-action";
import type { PendingApproval } from "@/types";

import { ToolApprovalDialog } from "./tool-approval-dialog";

/** How long the answer stays where its card was. */
const SETTLED_MS = 1800;

/**
 * The waiting call over the composer, and the answer it was given.
 *
 * Once answered, the card closes up into one line saying what was allowed, where
 * the eye already is, and that line leaves by itself.
 */
export function ApprovalDock({
  approval,
  onDecisions,
  ...props
}: Pick<ComponentProps<typeof ToolApprovalDialog>, "onDecisions" | "mayRemember" | "disabled"> & {
  approval: PendingApproval | null;
}) {
  const t = useTranslations("chat.approvals");
  const phrase = useActionPhrase();
  const [settled, setSettled] = useState<{ approved: boolean; text: string } | null>(null);
  useEffect(() => {
    if (settled === null) return;
    const timer = setTimeout(() => setSettled(null), SETTLED_MS);
    return () => clearTimeout(timer);
  }, [settled]);

  if (approval)
    return (
      <div className="pointer-events-auto rounded-2xl shadow-lg">
        <ToolApprovalDialog
          {...props}
          savedDecisions={approval.savedDecisions}
          actionRequests={approval.actionRequests}
          reviewConfigs={approval.reviewConfigs}
          onDecisions={(decisions, requests) => {
            const approved = decisions.every((decision) => decision.type === "approve");
            const action = [
              ...new Set(
                (requests ?? approval.actionRequests).map((request) => phrase(request.tool_name)),
              ),
            ].join(", ");
            if (action)
              setSettled({
                approved,
                text: t(approved ? "allowed" : "refused", { action }),
              });
            onDecisions(decisions, requests);
          }}
        />
      </div>
    );
  if (settled === null) return null;
  const Mark = settled.approved ? Check : X;
  return (
    <p
      role="status"
      data-approval-settled
      className="bg-card border-border mx-auto flex w-fit max-w-full items-center gap-2 rounded-full border px-3 py-1.5 text-sm shadow-sm"
    >
      <Mark
        aria-hidden
        className={settled.approved ? "text-success size-4 shrink-0" : "size-4 shrink-0"}
      />
      <span className="min-w-0 truncate">{settled.text}</span>
    </p>
  );
}
