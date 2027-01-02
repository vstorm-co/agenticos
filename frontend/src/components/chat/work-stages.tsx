"use client";

import { useState, type ReactNode } from "react";
import { Check, ChevronDown, CircleAlert } from "lucide-react";
import { useTranslations } from "next-intl";

import { DisclosureContent } from "@/components/ui/disclosure-content";
import { Spinner } from "@/components/ui/spinner";
import type { StepKind } from "@/lib/tool-catalog";
import { useToolStep } from "@/hooks/use-tool-step";
import type { McpServerRef } from "@/lib/tool-steps";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";
import { ServiceMarks, serviceOf } from "./service-mark";

/** What a stretch of steps was for, whichever tools it took. */
type Goal = "look" | "make" | "compute" | "ask" | "act";

const GOALS: Record<StepKind, Goal> = {
  read: "look",
  list: "look",
  search: "look",
  knowledge: "look",
  web: "look",
  skill: "look",
  write: "make",
  edit: "make",
  chart: "make",
  image: "make",
  audio: "make",
  video: "make",
  shell: "compute",
  code: "compute",
  delegate: "ask",
  mcp: "act",
  tool: "act",
};

/** Fewer steps than this are read as they are: a heading over each says less than the step. */
const WORTH_STAGES = 4;
/** What a closed stage names of its steps before it counts the rest. */
const NAMED = 2;

export interface WorkStage {
  goal: Goal;
  calls: ToolCall[];
}

/** A run of steps as the stages it went through, or none when it is short or all of a kind. */
export function stagesOf(
  calls: readonly ToolCall[],
  kindOf: (call: ToolCall) => StepKind,
): WorkStage[] {
  if (calls.length < WORTH_STAGES) return [];
  const stages: WorkStage[] = [];
  for (const call of calls) {
    const goal = GOALS[kindOf(call)];
    const last = stages.at(-1);
    if (last?.goal === goal) last.calls.push(call);
    else stages.push({ goal, calls: [call] });
  }
  // A turn that swaps between two tools at every step has no stages, only steps.
  return stages.length > 1 && stages.length <= calls.length / 2 ? stages : [];
}

/** One stage: what it was for, what came of it, and its steps when it is opened. */
export function WorkStageRow({
  stage,
  mcpServers,
  children,
}: {
  stage: WorkStage;
  mcpServers: McpServerRef[];
  children: ReactNode;
}) {
  const t = useTranslations("chat.steps");
  const stepOf = useToolStep(mcpServers);
  const [chosen, setChosen] = useState<boolean | null>(null);
  const running = stage.calls.some(
    (call) => call.status === "running" || call.status === "pending",
  );
  const failed = stage.calls.some((call) => call.status === "error");
  const asks = stage.calls.some(
    (call) => call.status === "awaiting_answer" || call.status === "awaiting_approval",
  );
  // A step that needs the reader is never behind a closed heading.
  const open = chosen ?? asks;
  const steps = stage.calls.map((call) => stepOf(call, call.status === "completed"));
  // Beside its logo a service needs no name: "Search threads", not "Gmail · Search threads".
  const labels = [...new Set(steps.map((step) => (serviceOf(step) && step.action) || step.label))];
  const id = `work-stage-${stage.calls[0]!.id}`;
  return (
    <div>
      <button
        type="button"
        id={id}
        aria-expanded={open}
        onClick={() => setChosen(!open)}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-11 flex min-h-8 w-full min-w-0 items-center gap-2 rounded-md px-1.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="flex size-5 shrink-0 items-center justify-center" aria-hidden>
          {running ? (
            <Spinner className="size-3.5" />
          ) : failed ? (
            <CircleAlert className="text-destructive size-3.5" />
          ) : (
            <Check className="size-3.5" />
          )}
        </span>
        <span className="text-foreground/85 shrink-0">{t("goal", { goal: stage.goal })}</span>
        <ServiceMarks steps={steps} />
        <span className="min-w-0 truncate text-xs" title={labels.join(", ")}>
          {labels.slice(0, NAMED).join(", ")}
          {labels.length > NAMED && ` +${labels.length - NAMED}`}
        </span>
        <ChevronDown
          aria-hidden
          className={cn(
            "ml-auto size-3 shrink-0 opacity-50 transition-transform",
            open && "rotate-180",
          )}
        />
        {running && <span className="sr-only">{t("running")}</span>}
      </button>
      <DisclosureContent open={open} triggerId={id}>
        <div className="pb-1 pl-5">{children}</div>
      </DisclosureContent>
    </div>
  );
}
