"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Pencil } from "lucide-react";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerRunsView } from "@/components/triggers/trigger-runs-view";
import { TriggerSummary } from "@/components/triggers/trigger-summary";
import { Button, Skeleton } from "@/components/ui";
import { SidePanel } from "@/components/ui/side-panel";
import { useRunTranscript } from "@/hooks/use-runs";
import { cn } from "@/lib/utils";
import type { Trigger } from "@/types/triggers";

/** Which run history to open on: a plain look, or the fire Run now just started. */
export interface OpenedRuns {
  activationId: string | null;
  jobId: string | null;
}

/**
 * A routine beside the list it was picked from: what it said last time, then
 * every time it ran.
 *
 * The answer comes first because that is what a routine is for; the runs under
 * it are for the day it did not arrive.
 */
export function RoutinePanel({
  trigger,
  opened,
  onClose,
}: {
  trigger: Trigger;
  opened: OpenedRuns;
  onClose: () => void;
}) {
  const t = useTranslations("triggers");
  const [editing, setEditing] = useState(false);
  return (
    <SidePanel
      title={trigger.name ?? trigger.agent_name ?? t("runsTitle")}
      subtitle={<TriggerSummary trigger={trigger} />}
      onClose={onClose}
      footer={
        trigger.can_manage && (
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
            <Pencil className="size-3.5" aria-hidden />
            {t("changeRoutine")}
          </Button>
        )
      }
    >
      {trigger.last_run_id !== null && (
        <LastAnswer
          key={trigger.last_run_id}
          runId={trigger.last_run_id}
          firedAt={trigger.last_fired_at}
        />
      )}
      <h3 className="text-muted-foreground pb-1 text-xs font-medium">{t("everyRun")}</h3>
      <div className="-mx-5">
        <TriggerRunsView
          trigger={trigger}
          activationId={opened.activationId}
          jobId={opened.jobId}
        />
      </div>
      {editing && (
        <TriggerFormDialog
          agentId={trigger.agent_id}
          open
          trigger={trigger}
          onOpenChange={(next) => !next && setEditing(false)}
        />
      )}
    </SidePanel>
  );
}

/** An answer longer than this is cut, with a button that shows the rest where it is. */
const LONG_ANSWER = 700;

/** What the agent wrote on its last run. A run this person may not read shows nothing. */
function LastAnswer({ runId, firedAt }: { runId: string; firedAt: string | null }) {
  const t = useTranslations("triggers");
  const locale = useLocale();
  const [whole, setWhole] = useState(false);
  const { transcript, isLoading, error } = useRunTranscript(runId);
  if (error) return null;
  // The hook holds the previous answer while the next one loads: another routine's.
  const loading = isLoading || (transcript != null && transcript.run_id !== runId);
  const answer = transcript?.items.findLast(
    (turn) => turn.role === "assistant" && turn.content.trim() !== "",
  );
  if (!loading && !answer) return null;
  const cut = !whole && (answer?.content.length ?? 0) > LONG_ANSWER;
  return (
    <section className="pb-6">
      <h3 className="text-muted-foreground flex items-baseline justify-between gap-3 pb-2 text-xs font-medium">
        {t("lastAnswer")}
        {firedAt && (
          <time dateTime={firedAt} className="font-normal">
            {new Date(firedAt).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" })}
          </time>
        )}
      </h3>
      {loading ? (
        <Skeleton className="h-40 w-full rounded-xl" />
      ) : (
        <>
          <div
            className={cn(
              "text-sm leading-relaxed",
              cut &&
                "max-h-80 overflow-hidden [mask-image:linear-gradient(to_bottom,black_80%,transparent)]",
            )}
          >
            <MarkdownContent content={answer?.content ?? ""} inertImages />
          </div>
          {cut && (
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground -ml-3"
              onClick={() => setWhole(true)}
            >
              {t("readWhole")}
            </Button>
          )}
        </>
      )}
    </section>
  );
}
