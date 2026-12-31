"use client";

import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, Input } from "@/components/ui";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { useAnswerParkedRun } from "@/hooks/use-agent-presence";
import { useDecideApproval } from "@/hooks/use-runs";
import {
  callToDecide,
  type PresenceParkedCall,
  type PresenceQuestion,
  type PresenceRun,
} from "@/lib/agent-presence-api";
import { getErrorMessage } from "@/lib/api-error";

/**
 * What a waiting run asks of the person, settled where they see it: the call it
 * parked, to approve or reject, or its question, to answer. Anything more than
 * one call's verdict or one plain question - several questions, several picks -
 * is left to the run's chat, which draws the full card.
 */
export function PresenceNeeds({
  run,
  agentName,
  onOpen,
}: {
  run: PresenceRun;
  agentName: string;
  /** Open the run where it happens, for what the sidebar does not settle. */
  onOpen: () => void;
}) {
  const t = useTranslations("chat.presence");
  const call = callToDecide(run);
  if (run.waiting_for === "approval" && call) {
    return <ApprovalNeed call={call} more={run.approvals.length - 1} />;
  }
  const asked = run.questions[0];
  const question = asked?.questions[0];
  if (run.waiting_for === "answer" && asked && question) {
    return simple(run.questions) ? (
      // Keyed by the question: the same run can ask again before the next
      // refresh, and the sent answer's state must not cover the new question.
      <QuestionNeed
        key={asked.tool_call_id}
        runId={run.run_id}
        asked={asked}
        question={question}
        agentName={agentName}
      />
    ) : (
      <div className="space-y-1.5 px-2 pb-2">
        <p className="text-sm">{question.question}</p>
        <Button size="sm" variant="outline" onClick={onOpen}>
          {t("answerInChat")}
        </Button>
      </div>
    );
  }
  return null;
}

function ApprovalNeed({ call, more }: { call: PresenceParkedCall; more: number }) {
  const t = useTranslations("chat.presence");
  const action = useActionPhrase();
  const queryClient = useQueryClient();
  const decide = useDecideApproval();
  const settle = (approved: boolean) =>
    decide.mutate(
      { id: call.id, approved },
      { onSettled: () => queryClient.invalidateQueries({ queryKey: ["agents", "presence"] }) },
    );

  return (
    <div className="space-y-1.5 px-2 pb-2">
      <p className="text-sm">
        {call.subagent_name
          ? t("approveVia", { action: action(call.tool_name), name: call.subagent_name })
          : action(call.tool_name)}
      </p>
      {more > 0 && (
        <p className="text-muted-foreground text-xs">{t("moreApprovals", { count: more })}</p>
      )}
      <div className="flex gap-1.5">
        {call.may_approve !== false && (
          <Button size="sm" disabled={decide.isPending} onClick={() => settle(true)}>
            {t("approve")}
          </Button>
        )}
        <Button
          size="sm"
          variant="outline"
          disabled={decide.isPending}
          onClick={() => settle(false)}
        >
          {t("reject")}
        </Button>
      </div>
    </div>
  );
}

/** One question with at most one pick: what the sidebar can answer. */
function simple(asked: PresenceQuestion[]): boolean {
  const only = asked.length === 1 ? asked[0] : undefined;
  return only?.questions.length === 1 && only.questions[0]?.multi_select !== true;
}

type Question = PresenceQuestion["questions"][number];

function QuestionNeed({
  runId,
  asked,
  question,
  agentName,
}: {
  runId: string;
  asked: PresenceQuestion;
  question: Question;
  agentName: string;
}) {
  const t = useTranslations("chat.presence");
  const tErrors = useTranslations("errors");
  const answer = useAnswerParkedRun();
  const [text, setText] = useState("");
  const send = (reply: { selected: string[]; answer: string }) =>
    answer.mutate(
      {
        runId,
        responses: { [asked.tool_call_id]: [{ ...reply, skipped: false }] },
      },
      {
        onError: (error) => toast.error(getErrorMessage(error, tErrors)),
      },
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const typed = text.trim();
    if (!typed) return;
    send({ selected: [], answer: typed });
  };
  const pick = (label: string) => send({ selected: [label], answer: "" });

  if (answer.isPending || answer.isSuccess) {
    return (
      <p className="text-muted-foreground px-2 pb-2 text-xs" role="status">
        {t("answerSent", { name: agentName })}
      </p>
    );
  }

  return (
    <div className="space-y-1.5 px-2 pb-2">
      <p className="text-sm">{question.question}</p>
      {(question.options ?? []).length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {(question.options ?? []).map((option) => (
            <Button
              key={option.label}
              size="sm"
              variant="outline"
              onClick={() => pick(option.label)}
            >
              {option.label}
            </Button>
          ))}
        </div>
      )}
      {question.allow_custom !== false && (
        <form className="flex gap-1.5" onSubmit={submit}>
          <Input
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("answerPlaceholder")}
            aria-label={t("answerLabel", { name: agentName })}
            className="h-8 text-sm"
          />
          <Button size="sm" type="submit" disabled={!text.trim()}>
            {t("send")}
          </Button>
        </form>
      )}
    </div>
  );
}
