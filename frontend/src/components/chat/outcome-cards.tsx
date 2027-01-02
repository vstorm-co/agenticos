"use client";

import Link from "next/link";
import { BellRing } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ErrorState } from "@/components/states";
import { getErrorMessage } from "@/lib/api-error";
import { Button } from "@/components/ui";
import { useConversationOutcomes, useSettleOutcome } from "@/hooks/use-outcomes";
import type { OutcomeAction } from "@/lib/outcomes-api";
import { cn } from "@/lib/utils";
import { useOfflineStore } from "@/stores/offline-store";

const ACTIONS: readonly OutcomeAction[] = ["acknowledge", "resolve", "mute"];

/**
 * Acknowledge, resolve or mute one outcome from wherever it is shown (#2575).
 *
 * The same three answers in the chat and in the Inbox: they are one outcome, so
 * answering in either closes both, and cancels what was still to be mailed or pushed.
 */
export function OutcomeActions({
  id,
  via,
  className,
}: {
  id: string;
  via: "inbox" | "chat";
  className?: string;
}) {
  const t = useTranslations("outcomes");
  const tErrors = useTranslations("errors");
  const { settle, isPending } = useSettleOutcome(via);
  return (
    <div className={cn("flex flex-wrap gap-2", className)}>
      {ACTIONS.map((action) => (
        <Button
          key={action}
          size="sm"
          variant={action === "resolve" ? "default" : "outline"}
          disabled={isPending}
          onClick={() =>
            void settle({ id, action }).catch((error: unknown) => {
              toast.error(getErrorMessage(error, tErrors));
            })
          }
        >
          {t(action)}
        </Button>
      ))}
    </div>
  );
}

/**
 * Open findings from this chat. The composer dock renders approval decisions.
 */
export function OutcomeCards({
  conversationId,
  className,
}: {
  conversationId: string;
  className?: string;
}) {
  const t = useTranslations("outcomes");
  const { outcomes, error, retry } = useConversationOutcomes(conversationId);
  // The banner says already that the server does not answer.
  const unreachable = useOfflineStore((state) => state.savedAt !== null);
  if (error && unreachable) return null;
  if (error)
    return (
      <ErrorState
        title={t("loadFailed")}
        cta={{ label: t("retry"), onClick: () => void retry() }}
        className={className}
      />
    );
  const visible = outcomes.filter((outcome) => outcome.kind !== "approval_requested");
  if (visible.length === 0) return null;
  return (
    <ul aria-label={t("label")} className={cn("space-y-2", className)}>
      {visible.map((outcome) => (
        <li
          key={outcome.id}
          aria-label={outcome.summary}
          className="border-border bg-card relative flex flex-col gap-3 rounded-xl border p-3 sm:flex-row sm:items-center"
        >
          <BellRing
            className="text-muted-foreground size-4 shrink-0 max-sm:absolute max-sm:top-3.5"
            aria-hidden
          />
          <div className="min-w-0 flex-1 max-sm:ps-7">
            <p className="text-sm font-medium text-pretty">{outcome.summary}</p>
            {outcome.context_url && (
              <Link
                href={outcome.context_url}
                prefetch={false}
                className="text-muted-foreground touch-hit text-xs underline-offset-4 hover:underline"
              >
                {t("open")}
              </Link>
            )}
          </div>
          <OutcomeActions id={outcome.id} via="chat" />
        </li>
      ))}
    </ul>
  );
}
