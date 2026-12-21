import type { MessagePart, ToolCall } from "@/types";
import { retainQuestionAnswerResult } from "./question-answers";
import { toolLookupName } from "./tool-identity";
import { drawnUnderTheAnswer } from "./turn-extras";

/** A late streaming frame cannot reopen a completed invocation or erase its result. */
export function mergeToolCall(previous: ToolCall, incoming: Partial<ToolCall>): ToolCall {
  if (incoming.status === "pending" && previous.status !== "pending") return previous;
  const terminal = previous.status === "completed" || previous.status === "error";
  if (
    terminal &&
    incoming.status &&
    ["pending", "running", "awaiting_answer", "awaiting_approval", "unfinished"].includes(
      incoming.status,
    )
  )
    return previous;
  const result = incoming.result ?? previous.result;
  return {
    ...previous,
    ...incoming,
    result:
      toolLookupName(previous) === "ask_user_question"
        ? retainQuestionAnswerResult(incoming.args ?? previous.args, previous.result, result)
        : result,
  };
}

/** Preserve arrival order while repeated frames update a call in place. */
export function canonicalParts(parts: readonly MessagePart[]): MessagePart[] {
  const latest = new Map<string, MessagePart>();
  for (const part of parts) {
    const key =
      part.type === "tool" && part.toolCall ? `tool:${part.toolCall.id}` : `part:${part.id}`;
    const previous = latest.get(key);
    latest.set(
      key,
      previous
        ? {
            ...part,
            id: previous.id,
            ...(part.toolCall && previous.toolCall
              ? { toolCall: mergeToolCall(previous.toolCall, part.toolCall) }
              : {}),
          }
        : part,
    );
  }
  return [...latest.values()];
}

export function isQuestionCall(call: ToolCall): boolean {
  return toolLookupName(call) === "ask_user_question";
}

export function isQuestionRun(run: PartRun): boolean {
  return (
    run.kind === "tools" &&
    run.parts.every((part) => part.toolCall && isQuestionCall(part.toolCall))
  );
}

export type PartRun =
  | {
      kind: "tools";
      /** Never empty: the run exists because a call opened it. */
      parts: [MessagePart, ...MessagePart[]];
      /** Whether this run ends the turn, which is what may still be streaming. */
      isLast: boolean;
    }
  | {
      kind: "other";
      part: MessagePart;
      content: string;
      isLast: boolean;
      questionParts?: MessagePart[];
    };

type WorkPartGroup =
  { kind: "work"; runs: [PartRun, ...PartRun[]] } | { kind: "visible"; run: PartRun };

/**
 * Match only a complete trailing sequence of text parts. Matching an earlier
 * occurrence would lose repeated answers, especially across tool rounds.
 * Saved messages may contain all the narration when a run parked or stopped.
 */
export function settleText(
  parts: MessagePart[],
  output: string,
  status: "completed" | "partial",
  messageId: string,
): MessagePart[] {
  const last = parts.findLastIndex((part) => part.type === "text");
  if (status === "partial") {
    return parts.map((part, i) =>
      part.type !== "text"
        ? part
        : { ...part, phase: i === parts.length - 1 ? "partial" : "progress" },
    );
  }
  if (!output.trim()) return parts;
  let boundary = parts.length;
  let remaining = output;
  while (boundary > 0 && remaining) {
    const part = parts[boundary - 1]!;
    if (part.type !== "text" || !part.content || !remaining.endsWith(part.content)) break;
    remaining = remaining.slice(0, -part.content.length);
    boundary--;
  }
  if (remaining) {
    // A structured answer may only arrive on final_result. A parked
    // segment with the same run ID can instead contain just its own prose.
    if (
      last >= 0 &&
      (last === parts.length - 1 ||
        parts
          .filter((p) => p.type === "text")
          .map((p) => p.content)
          .join("") === output)
    )
      return parts;
    if (parts.some((p) => p.type === "ask_user" || (p.toolCall && isQuestionCall(p.toolCall))))
      return parts;
    boundary = parts.length;
    parts = [...parts, { id: messageId + "-output", type: "text", content: output }];
  }
  return parts.map((part, i) =>
    part.type !== "text" ? part : { ...part, phase: i >= boundary ? "final" : "progress" },
  );
}

/** Only fold narration linked to visible tool work, never across a question or card. */
export function groupWorkParts(
  runs: PartRun[],
  { foldProgress = false }: { foldProgress?: boolean } = {},
): WorkPartGroup[] {
  const progress = new Set<PartRun>();
  if (foldProgress) {
    let workAhead = false;
    for (let index = runs.length - 1; index >= 0; index -= 1) {
      const run = runs[index]!;
      if (run.kind === "other" && run.part.type === "text") {
        if (run.part.phase === "final" || run.part.phase === "partial") {
          workAhead = false;
        } else if (workAhead) progress.add(run);
      } else {
        workAhead =
          run.kind === "other" && run.part.type === "thinking"
            ? workAhead
            : run.kind === "tools" &&
              !isQuestionRun(run) &&
              !run.parts.some(
                (p) =>
                  p.toolCall?.status === "awaiting_approval" ||
                  p.toolCall?.status === "awaiting_answer",
              );
      }
    }
  }
  const groups: WorkPartGroup[] = [];
  for (const run of runs) {
    if (
      isQuestionRun(run) ||
      (run.kind === "other" && run.part.type !== "thinking" && !progress.has(run))
    ) {
      groups.push({ kind: "visible", run });
      continue;
    }
    const previous = groups.at(-1);
    if (previous?.kind === "work") previous.runs.push(run);
    else groups.push({ kind: "work", runs: [run] });
  }
  return groups;
}

/**
 * The turn's parts, with consecutive tool calls gathered into one run.
 *
 * Grouping is what makes the steps read as one thread: the rail they hang from has to
 * be a single element, because a border on each row leaves gaps between them and a
 * dashed line says something this does not mean. A part of any other kind - text, or
 * thinking - closes the run, which is right: the agent said something, so what follows
 * is a new stretch of work.
 *
 * Empty text and thinking parts are dropped rather than rendered as empty bubbles,
 * which is what the flat map did with them.
 */
export function runsOf(parts: MessagePart[]): PartRun[] {
  const runs: PartRun[] = [];
  for (const part of canonicalParts(parts)) {
    if (part.type === "tool" && part.toolCall) {
      // Drawn under the answer instead - buttons, a card - by `TurnExtras`.
      if (drawnUnderTheAnswer(toolLookupName(part.toolCall))) continue;
      const open = runs.at(-1);
      if (open?.kind === "tools" && isQuestionRun(open) === isQuestionCall(part.toolCall))
        open.parts.push(part);
      else runs.push({ kind: "tools", parts: [part], isLast: false });
      continue;
    }
    if (part.type === "ask_user") {
      const previous = runs.at(-1);
      if (previous?.kind === "other" && previous.part.type === "ask_user")
        previous.questionParts?.push(part);
      else runs.push({ kind: "other", part, questionParts: [part], content: "", isLast: false });
      continue;
    }
    if (part.type === "workflow_run" || part.type === "phone_call" || part.type === "model_setup") {
      runs.push({ kind: "other", part, content: "", isLast: false });
      continue;
    }
    if (part.type === "steer" && part.content) {
      runs.push({ kind: "other", part, content: part.content, isLast: false });
      continue;
    }
    if (
      (part.type === "text" || part.type === "thinking") &&
      part.content !== undefined &&
      part.content !== ""
    ) {
      runs.push({ kind: "other", part, content: part.content, isLast: false });
    }
  }
  const last = runs.at(-1);
  if (last !== undefined) last.isLast = true;
  return runs;
}
