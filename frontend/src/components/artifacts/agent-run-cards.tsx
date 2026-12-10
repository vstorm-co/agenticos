"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { Bot, Download, FileText, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { FileViewer } from "@/components/files/file-viewer";
import { Badge, Button, QuestionPrompt } from "@/components/ui";
import type { AgentRunView } from "@/hooks/use-artifact-actions";
import { answerParkedRun, type QuestionAnswer } from "@/lib/agent-presence-api";
import { toAskUserQuestions } from "@/lib/ask-user-questions";
import { ROUTES } from "@/lib/constants";
import { presentedFileAccess, type PresentedFile } from "@/lib/presented-file";
import type { AskUserAnswer } from "@/types/chat";
import type { ParkedQuestion } from "@/types/runs";

const NO_FOCUS = { autoFocus: false } as const;

const SHOWN = new Set(["queued", "running", "awaiting_answer", "awaiting_approval", "completed"]);

const VARIANT: Record<string, "secondary" | "warning" | "success" | "destructive"> = {
  awaiting_answer: "warning",
  awaiting_approval: "warning",
  completed: "success",
};

interface Props {
  runs: readonly AgentRunView[];
  /** The person answered a run's questions: it is read again until it settles. */
  onAnswered: (runId: string) => void;
  onDismiss: (runId: string) => void;
}

/**
 * The agent runs a page started (#3898), above the page: how each stands, the
 * questions it waits on - answered here, through the run's own answers route, so the
 * same run goes on in its conversation - and the files it presented, opened or
 * downloaded where they are kept under the person's own access. Nothing is copied.
 */
export function AgentRunCards({ runs, onAnswered, onDismiss }: Props) {
  return (
    <>
      {runs.map((item) => (
        <AgentRunCard
          key={item.runId}
          item={item}
          onAnswered={() => onAnswered(item.runId)}
          onDismiss={() => onDismiss(item.runId)}
        />
      ))}
    </>
  );
}

function AgentRunCard({
  item,
  onAnswered,
  onDismiss,
}: {
  item: AgentRunView;
  onAnswered: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslations("artifacts.agentRun");
  const [opening, setOpening] = useState<PresentedFile | null>(null);
  const { run } = item;
  const answer = useMutation({
    mutationFn: ({ runId, responses }: { runId: string; responses: Responses }) => {
      // The server goes on with the run inside this request: the card reads it as it does.
      const sent = answerParkedRun(runId, responses);
      onAnswered();
      return sent;
    },
    onError: () => toast.error(t("answerFailed")),
  });
  const asking = run.status === "awaiting_answer" && run.agent_run_id && run.questions?.length;
  const results = run.results ?? [];
  const status = SHOWN.has(run.status) ? run.status : "failed";

  return (
    <section
      aria-label={t("title", { name: item.name })}
      className="bg-muted/25 shrink-0 space-y-2 border-b px-3 py-2 text-sm"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Bot className="h-4 w-4 shrink-0" aria-hidden />
        <span className="min-w-0 truncate font-medium">{item.name}</span>
        <Badge variant={VARIANT[status] ?? (status === "failed" ? "destructive" : "secondary")}>
          {t(`status.${status}`)}
        </Badge>
        <div className="ms-auto flex items-center gap-1.5">
          {run.conversation_id && (
            <Button size="sm" variant="outline" asChild>
              <Link href={`${ROUTES.CHAT}?id=${encodeURIComponent(run.conversation_id)}`}>
                {t("openConversation")}
              </Link>
            </Button>
          )}
          {run.finished && (
            <Button
              size="icon"
              variant="ghost"
              className="size-8"
              aria-label={t("close")}
              onClick={onDismiss}
            >
              <X className="h-4 w-4" aria-hidden />
            </Button>
          )}
        </div>
      </div>
      {run.error_message && <p className="text-destructive text-xs">{run.error_message}</p>}
      {asking && run.agent_run_id && (
        <QuestionPrompt
          // A new round of questions on the same run is a new form, not the last one's answers.
          key={(run.questions ?? []).map((call) => call.tool_call_id).join("-")}
          embedded
          // A question arriving while the person works in the page must not take their keyboard.
          {...NO_FOCUS}
          questions={toAskUserQuestions(
            (run.questions ?? []).flatMap((call) => call.questions),
            run.agent_run_id,
          )}
          disabled={answer.isPending}
          onComplete={(answers) =>
            answer.mutate({
              runId: run.agent_run_id ?? "",
              responses: responsesFor(run.questions ?? [], answers),
            })
          }
        />
      )}
      {results.length > 0 && (
        <div className="space-y-1">
          <p className="text-muted-foreground text-xs">{t("results")}</p>
          <ul className="space-y-1">
            {results.map((file) => (
              <li
                key={`${JSON.stringify(file.origin)}:${file.path}`}
                className="flex items-center gap-2"
              >
                <FileText className="h-4 w-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1 truncate">{file.name}</span>
                <Button size="sm" variant="ghost" onClick={() => setOpening(file)}>
                  {t("open")}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={t("downloadNamed", { name: file.name })}
                  onClick={() =>
                    void presentedFileAccess(file, file.path)
                      .download()
                      .catch(() => toast.error(t("downloadFailed")))
                  }
                >
                  <Download className="h-3.5 w-3.5" aria-hidden />
                  {t("download")}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {opening !== null && (
        <FileViewer
          file={{ name: opening.name, path: opening.path, size: opening.size ?? undefined }}
          access={presentedFileAccess(opening, opening.path)}
          onClose={() => setOpening(null)}
        />
      )}
    </section>
  );
}

type Responses = Record<string, QuestionAnswer[]>;

/** Parallel questions are answered together, under each call's own id. */
function responsesFor(parked: readonly ParkedQuestion[], answers: AskUserAnswer[]): Responses {
  let offset = 0;
  return Object.fromEntries(
    parked.map((call) => {
      const given = answers.slice(offset, offset + call.questions.length);
      offset += call.questions.length;
      return [
        call.tool_call_id,
        given.map((one) => ({
          selected: one.selected ?? [],
          answer: one.answer,
          skipped: one.skipped,
        })),
      ] as const;
    }),
  );
}
