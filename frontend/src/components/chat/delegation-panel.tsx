"use client";

import { useChatCostsVisible } from "@/components/settings/console-experience-provider";
import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useMoney } from "@/components/providers/currency-provider";
import { ChevronDown, CopyPlus } from "lucide-react";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { useAgents, useModelProviders, usePermissions } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { newSpecialist, specialistNameError } from "@/lib/agent-spec";
import { cn } from "@/lib/utils";
import { childrenOf, delegateOf, rootsOf, type DelegateRef } from "@/lib/delegations";
import { DelegateFace } from "./delegate-face";
import { DelegationChat } from "./delegation-chat";
import { STATUS_KEY } from "./delegation-sheet";
import { delegationStep } from "@/lib/tool-steps";
import { Button } from "@/components/ui";
import { Perm } from "@/types/permissions";
import type { Delegation, DelegationStatus, SpecialistDefinition } from "@/types";
import { AgentStep } from "./agent-step";
import { MarkdownContent } from "./markdown-content";

const FINISHED: ReadonlySet<DelegationStatus> = new Set(["completed", "failed", "cancelled"]);

/**
 * What the specialists are doing, one collapsible block per delegation.
 *
 * **One panel per `task_id`, never interleaved text.** A fan-out is three
 * specialists generating at once, and their deltas arrive on one socket in
 * whatever order the models produce them - folded into the transcript they read as
 * one paragraph written by three people, which is worse than no streaming at all.
 * `task_id` is the whole reason the contract carries one.
 *
 * **Its own block, not part of the assistant's message.** A child's text is not the
 * parent's answer: inlining it would put words in the parent's mouth that its own
 * model never generated, and the conversation is persisted from that message.
 *
 * **Nested by depth.** A specialist that delegates further is legal up to
 * `max_depth`, and "the researcher is working" and "the researcher's own assistant
 * is working" are different sentences.
 */
export function DelegationPanels({
  delegations,
  agents = [],
  parent,
  settled = false,
  conversation = false,
}: {
  delegations: Delegation[];
  /** The agents the reader can see, which give a delegate its name and face. */
  agents?: readonly DelegateRef[];
  /** The agent that handed the work out, at the head of the strip. */
  parent?: DelegateRef;
  /**
   * The turn has answered. A finished exchange it waited for is drawn under the
   * answer as "Talked it through with…", and a coding task as its saved report,
   * so only work that outlives the turn stays here.
   */
  settled?: boolean;
  /** The turn is still running: draw the delegations as a conversation. */
  conversation?: boolean;
}) {
  const retained = delegations.filter(
    (delegation) =>
      !(
        settled &&
        FINISHED.has(delegation.status) &&
        (delegation.harness !== null ||
          (delegation.specialist === null && delegation.mode !== "async"))
      ),
  );
  // A finished parent may leave a promotable child behind. Keep that child at
  // the root rather than nesting it under a panel no longer on screen.
  const retainedIds = new Set(retained.map((delegation) => delegation.taskId));
  const visible = retained.map((delegation) =>
    delegation.parentTaskId !== null && !retainedIds.has(delegation.parentTaskId)
      ? { ...delegation, parentTaskId: null }
      : delegation,
  );
  const roots = rootsOf(visible);
  if (roots.length === 0) return null;
  // Preserve the exchange after completion; promotable specialists retain their controls.
  if (
    conversation ||
    (settled &&
      visible.every((delegation) => delegation.harness === null && delegation.specialist === null))
  )
    return <DelegationChat delegations={visible} agents={agents} parent={parent} />;
  return (
    <div className="space-y-1 pb-2">
      {roots.map((delegation) => (
        <DelegationPanel
          key={delegation.taskId}
          delegation={delegation}
          all={visible}
          agents={agents}
        />
      ))}
    </div>
  );
}

/**
 * How the delegate's name reads at a glance.
 *
 * A table rather than a chain of conditions: the four statuses are exhaustive, so
 * there is nothing to fall through to and nothing to test about falling through.
 */
const TONE: Record<DelegationStatus, string> = {
  running: "text-brand animate-pulse",
  completed: "text-muted-foreground",
  failed: "text-destructive",
  cancelled: "text-muted-foreground",
  // The warning colour a parked tool call uses (`AgentStep`'s `parked` state): waiting for a
  // person, not working and not done - and never a spinner, which is a lie that
  // does not resolve until somebody decides.
  awaiting_approval: "text-warning-ink",
};

/**
 * One delegation: who is working, on what, and what it cost.
 *
 * Open while it runs and closed once it is over, which is the rule the tool steps
 * follow too: what somebody is watching is worth the room, and what has finished is
 * worth a line they can open. The header keeps the name, the outcome and the cost
 * either way, so closing hides nothing a reader needs in order to decide to look.
 */
function DelegationPanel({
  delegation,
  all,
  agents,
}: {
  delegation: Delegation;
  all: Delegation[];
  agents: readonly DelegateRef[];
}) {
  const t = useTranslations("chat.delegation");
  const money = useMoney();
  const locale = useLocale();
  const costsVisible = useChatCostsVisible();
  const tTools = useTranslations("chat.tools");
  const tNode = useTranslations("workflowNodes.node");
  const { can } = usePermissions();
  // Closed even while it works: three delegates streaming their briefs, steps and
  // drafts at once was a wall nobody could follow. The header says who, where
  // they are and how many actions they have taken; the rest is one click away.
  const [open, setOpen] = useState(false);
  // The render-time transition `ToolCallCard` uses rather than an effect: a panel
  // that has finished must not be shown open for a frame first. Comparing against
  // the status last *seen* is also what keeps a replayed delegation - mounted
  // already finished - closed, where an effect on `status` would close it after a
  // visible frame and `useChanged` would report the mount pass as a change.
  //
  // Closed on *any* change rather than on a change to a terminal status: the only
  // transition a delegation can make is `running` to one of the three outcomes -
  // no frame puts it back - so a condition on that would be a branch nothing can
  // take, and this codebase's coverage gate is right to notice one.
  const [seen, setSeen] = useState(delegation.status);
  if (seen !== delegation.status) {
    setSeen(delegation.status);
    setOpen(false);
  }

  const children = childrenOf(all, delegation.taskId);
  const delegate = delegateOf(delegation, agents);

  return (
    <div className="border-foreground/10 border-l pl-3.5">
      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        aria-expanded={open}
        className="hover:text-foreground flex max-w-full min-w-0 items-center gap-2 rounded-md py-1 text-left"
      >
        {/* A delegation that is still out wears the orb the step list gives a
            delegate tool: a constellation wiring itself, which is what handing
            work to another agent looks like. Once it lands the glyph comes
            back, because the panel is then a record rather than a report. */}
        {/* The delegate's own face, thinking while it works - the same face it
            wears in the agent list and on its own conversations. */}
        <DelegateFace
          who={delegate}
          thinking={delegation.status === "running"}
          className="h-5 w-5"
        />
        <span className="text-foreground/80 min-w-0 truncate text-sm font-medium">
          {delegate.name}
        </span>
        <span className={cn("shrink-0 text-sm", TONE[delegation.status])}>
          {t(STATUS_KEY[delegation.status])}
        </span>
        {delegation.steps.length > 0 && (
          <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
            {t("actionCount", { count: delegation.steps.length })}
          </span>
        )}
        {/* A background delegation reports *after* the parent has answered, so
            saying which kind it is at the start is what stops the panel reading as
            an answer that never arrived. */}
        {delegation.mode === "async" && (
          <span className="text-muted-foreground shrink-0 font-mono text-xs tracking-wider uppercase">
            {t("background")}
          </span>
        )}
        {/* A fan-out of five is six model conversations against one budget, and a
            reader who cannot see the split has no way to tell an expensive
            specialist from a cheap one. */}
        {costsVisible && delegation.costUsd !== null && (
          <span
            className="text-muted-foreground shrink-0 font-mono text-xs"
            title={t("tokens", {
              input: delegation.inputTokens ?? 0,
              output: delegation.outputTokens ?? 0,
            })}
          >
            {money.cost(delegation.costUsd, locale)}
          </span>
        )}
        <ChevronDown
          className={cn(
            "text-muted-foreground h-3 w-3 shrink-0 transition-transform",
            open && "rotate-180",
          )}
          aria-hidden
        />
      </button>

      {open && (
        <div className="space-y-2 pb-2">
          {/* What it was asked, first: a delegation whose brief nobody can see is a
              black box that costs money. */}
          <p className="text-muted-foreground border-foreground/10 border-l pl-3 text-xs leading-relaxed">
            {delegation.prompt}
          </p>

          {delegation.thinking !== "" && (
            <pre className="text-muted-foreground border-foreground/10 max-h-40 overflow-y-auto border-l pl-3 text-xs leading-relaxed whitespace-pre-wrap">
              {delegation.thinking}
            </pre>
          )}

          {delegation.steps.length > 0 && (
            <div className="border-foreground/10 space-y-0.5 border-l pl-3.5">
              {delegation.steps.map((step) => {
                // The delegate's own tools - the only place a reader learns that the
                // researcher searched a collection the parent cannot even see. A
                // plain row rather than something openable, and that is the contract
                // rather than a rendering choice: the frames carry no arguments and
                // no result, so there is nothing behind a chevron. See
                // `DelegationStep`.
                const shown = delegationStep(step, tTools, tNode);
                return (
                  <AgentStep
                    key={step.id}
                    label={shown.label}
                    detail={shown.detail}
                    kind={shown.kind}
                    brand={shown.brand}
                    state={step.ok === null ? "running" : step.ok ? "done" : "error"}
                    expanded={false}
                  />
                );
              })}
            </div>
          )}

          {delegation.text !== "" && (
            <div className="prose-sm max-w-none text-sm leading-relaxed">
              <MarkdownContent content={delegation.text} />
            </div>
          )}

          {delegation.error !== null && (
            <p className="text-destructive-ink text-xs leading-relaxed">{delegation.error}</p>
          )}

          {/* The run this delegation produced, which is the only place its cost,
              its model and its tokens are recorded as its own rather than folded
              into the parent's. In the body rather than the header, because the
              header is a button and a link inside one is not a link.

              Absent for an inline specialist, which gets no run row at all - the
              same shape as an unlinked delegate in the approval queue, where a
              missing id means there is no page rather than a forgotten link. And
              absent for a caller without `runs:view`, who would land on a page
              the server refuses. */}
          {delegation.runId !== null && can(Perm.runsView) && (
            <Link
              href={`${ROUTES.RUNS}?run=${delegation.runId}`}
              className="text-muted-foreground hover:text-foreground inline-block text-xs underline underline-offset-4"
            >
              {t("openInRunHistory")}
            </Link>
          )}

          {/* A specialist the model invented is persisted nowhere, so keeping it is
              a decision that can only be made while the run is still on screen -
              this is that window. Shown only when the frame carried a definition (a
              dynamic specialist, not a delegate or inline one) and only to a caller
              who may create an agent, which is what promoting does. */}
          {delegation.specialist !== null && can(Perm.agentsCreate) && (
            <PromoteDynamicSpecialist
              name={delegation.subagent}
              definition={delegation.specialist}
            />
          )}

          {/* Nested under the work that produced them: a specialist delegates
              partway through, so its own delegates belong after what it had said by
              then rather than above it. */}
          {children.map((child) => (
            <DelegationPanel key={child.taskId} delegation={child} all={all} agents={agents} />
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Keep a specialist the model invented, by promoting it to a draft agent.
 *
 * Mounted only for a dynamic delegation whose definition the frame carried, so the
 * model-profile query runs for those panels alone rather than every one. The
 * specialist named its model by the label an author sees; a standalone agent is
 * keyed by the profile's id, so it is resolved here - and a label that no longer
 * resolves (a profile deleted since) promotes with no model, leaving the draft to
 * ask for one before it can publish rather than failing the promote.
 *
 * The name is the model's own - whatever it chose when it invented the specialist,
 * which the library allows but the backend `SpecialistSpec` may reject (its pattern
 * and length). A person cannot edit it in chat, so the control refuses up front
 * with the reason - the same disable the Builder's `SpecialistEditor` does on a
 * name it would fail to publish - rather than letting the promote 422 into a toast.
 */
function PromoteDynamicSpecialist({
  name,
  definition,
}: {
  name: string;
  definition: SpecialistDefinition;
}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("chat.delegation");
  // The name-error copy lives with the Builder's, keyed off the same helper; a
  // second translator reaches it without duplicating the strings into `chat`.
  const tAgents = useTranslations("agents");
  const { profiles } = useModelProviders();
  const { promote } = useAgents();
  const nameError = specialistNameError(name);
  const modelProfileId = profiles.find((profile) => profile.label === definition.model)?.id ?? null;

  const onPromote = () =>
    promote.mutate(
      {
        specialist: {
          ...newSpecialist(),
          name,
          description: definition.description,
          instructions: definition.instructions,
          model_profile_id: modelProfileId,
        },
        // A dynamic specialist always names its own model, so there is no parent
        // model to fall back to.
        fallbackModelProfileId: null,
      },
      {
        onSuccess: (agent) => toast.success(t("specialistPromoted", { name: agent.name })),
        onError: (error) => toast.error(getErrorMessage(error, tErrors)),
      },
    );

  return (
    <div>
      <Button
        variant="outline"
        size="sm"
        // A promoted specialist keeps its name as the new agent's handle, so a name
        // the backend would refuse cannot be promoted - the same guard the Builder
        // puts on its own promote button.
        disabled={promote.isPending || nameError !== null}
        onClick={onPromote}
      >
        <CopyPlus className="h-3.5 w-3.5" />
        {t("promoteSpecialist")}
      </Button>
      {nameError !== null ? (
        <p className="text-destructive-ink mt-1 text-xs leading-relaxed">{tAgents(nameError)}</p>
      ) : (
        <p className="text-muted-foreground mt-1 text-xs leading-relaxed">
          {t("promoteSpecialistDetail")}
        </p>
      )}
    </div>
  );
}
