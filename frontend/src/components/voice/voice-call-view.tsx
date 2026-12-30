"use client";

import { Wrench } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { Spinner } from "@/components/ui";
import { QuestionPrompt } from "@/components/ui/question-prompt";
import { ThinkingOrb } from "@/components/ui/thinking-orb";
import type { VoiceSession } from "@/hooks/use-voice-session";
import { toolCaption } from "@/lib/agent-step-captions";
import { toAskUserQuestions } from "@/lib/ask-user-questions";
import { glideOrJump } from "@/lib/motion";
import { scrollWithin } from "@/lib/scroll-within";
import { viewState } from "@/lib/voice/call-reducer";
import type { Agent } from "@/types/agents";

import { callActive, useSecondClock } from "./voice-call-bar";
import {
  VoiceApprovalCard,
  VoiceApprovalSettled,
  VoiceApprovalUnavailable,
} from "./voice-approval-card";
import type { VoiceEndingCopy } from "./voice-call-strip";
import { VoiceCallSummary } from "./voice-call-summary";
import { VoiceFace } from "./voice-face";
import { VoiceCaptions, type LiveTurn } from "./voice-captions";

export { callActive, useVoiceCallHint, VoiceCallBar } from "./voice-call-bar";

/**
 * Bring the approval waiting on the call into view and put focus on Approve -
 * the call bar strip's "Show card", for a person who scrolled up meanwhile.
 */
export function showVoiceApproval(): void {
  const card = document.querySelector<HTMLElement>("[data-voice-approval]");
  if (card === null) return;
  scrollWithin(card, "center", glideOrJump());
  card.querySelector<HTMLElement>("[data-voice-approve]")?.focus({ preventScroll: true });
}

/**
 * A row in the agent's column of the conversation: under its avatar's gutter
 * where the captions keep one, or at the column's edge where the page draws
 * its turns full width with the face above them (`/chat`), so a tool step or
 * an approval does not start a face's width to the right of the answer.
 */
function AgentRow({ flush, children }: { flush: boolean; children: ReactNode }) {
  if (flush) return <div className="py-2">{children}</div>;
  return (
    <div className="flex gap-2 py-2 sm:gap-4">
      <div className="w-8 shrink-0 sm:w-9" />
      <div className="max-w-[85%] min-w-0 flex-1">{children}</div>
    </div>
  );
}

/**
 * The call, in the conversation (#54) - the half of the call view that is not
 * the bar. Turns arrive as ordinary messages with the live caption inside
 * them; while the agent thinks or runs a tool it says so where its answer will
 * be; an approval appears as a card with the exact arguments, and stays as the
 * record once decided; questions the agent asks appear as the chat's card, which
 * a tap or the caller's own words answer; and the call's end lands as a summary card. Saved turns
 * reach the conversation itself, and `hidden` - the turns it already holds -
 * keeps each from being drawn twice.
 */
export function VoiceCallFeed({
  session,
  agentName,
  agent,
  canDecide,
  hidden,
  onCallAgain,
  onContinueInText,
  callerAvatar,
  agentAvatar,
  endingCopy,
  renderTurn,
  renderThinking,
}: {
  session: VoiceSession;
  agentName: string;
  agent?: Agent;
  canDecide: boolean;
  hidden: ReadonlySet<string>;
  onCallAgain: () => void;
  /** End the call to carry on in text; the page decides where focus goes. */
  onContinueInText: () => void;
  /** The caller's and the agent's faces in a caption, for a page that draws its turns its own way. */
  callerAvatar?: ReactNode;
  agentAvatar?: ReactNode;
  /** How the call's end is put, when not in the console's `chat.voice` words. */
  endingCopy?: VoiceEndingCopy;
  /** How a turn is drawn while it is spoken - see `VoiceCaptions`. */
  renderTurn?: (turn: LiveTurn) => ReactNode;
  /**
   * How the agent thinking is drawn, where the page has a look of its own for
   * it - `/chat`'s is the agent's message with its thinking capsule, which the
   * spoken answer then takes over in place.
   */
  renderThinking?: () => ReactNode;
}) {
  const t = useTranslations("chat");
  const tTools = useTranslations("chat.tools");
  const { call } = session;
  const { approval, questions } = call;
  const now = useSecondClock(approval !== null);
  if (call.phase === "idle") return null;
  const live = callActive(session);
  const view = viewState(call);
  const flush = renderTurn !== undefined;
  return (
    <div data-testid="voice-call-feed">
      <VoiceCaptions
        captions={call.captions}
        agentName={agentName}
        agent={agent}
        hidden={hidden}
        speaking={live}
        callerAvatar={callerAvatar}
        agentAvatar={agentAvatar}
        renderTurn={renderTurn}
      />
      {live && view === "thinking" && renderThinking?.()}
      {live && view === "thinking" && !renderThinking && (
        <AgentRow flush={flush}>
          <span
            role="status"
            className="bg-foreground/[0.04] inline-flex items-center gap-2 rounded-full py-1 pr-3.5 pl-1.5"
          >
            <ThinkingOrb state="breathing" size={20} className="h-7 w-7" />
            <span className="text-muted-foreground text-xs">{t("thinking")}</span>
          </span>
        </AgentRow>
      )}
      {live && view === "tool" && call.tool !== null && (
        <AgentRow flush={flush}>
          <div
            aria-busy="true"
            className="bg-card flex items-center gap-2 rounded-xl border px-3 py-2 text-sm"
          >
            <span className="bg-muted text-muted-foreground grid h-[26px] w-[26px] shrink-0 place-items-center rounded-lg">
              <Wrench className="h-3.5 w-3.5" aria-hidden />
            </span>
            <span className="min-w-0 flex-1">
              <span className="voice-call-shimmer font-medium">
                {toolCaption(call.tool, tTools)}
              </span>{" "}
              <code className="bg-muted rounded px-1 font-mono text-xs">{call.tool}</code>
            </span>
            <Spinner className="text-muted-foreground h-3.5 w-3.5" />
          </div>
        </AgentRow>
      )}
      {call.settled && (
        <AgentRow flush={flush}>
          <VoiceApprovalSettled settled={call.settled} />
        </AgentRow>
      )}
      {approval && (
        <AgentRow flush={flush}>
          <VoiceApprovalCard
            approval={approval}
            now={now}
            canDecide={canDecide}
            onDecide={(approve) => session.decide(approval.id, approve)}
          />
        </AgentRow>
      )}
      {live && questions && (
        <AgentRow flush={flush}>
          <QuestionPrompt
            key={questions.id}
            questions={toAskUserQuestions(questions.questions)}
            onComplete={(answers) => session.answer(questions.id, answers)}
          />
        </AgentRow>
      )}
      {live && call.approvalUnavailable && (
        <AgentRow flush={flush}>
          <VoiceApprovalUnavailable
            tool={call.approvalUnavailable.tool}
            args={call.approvalUnavailable.args}
            onDismiss={session.dismissUnavailable}
            onEndCall={onContinueInText}
          />
        </AgentRow>
      )}
      {live && agent && approval === null && questions === null && !call.approvalUnavailable && (
        <VoiceFace agent={agent} view={view} />
      )}
      {/* There from the call's start, so the summary landing in it is announced. */}
      <div role="status" aria-live="polite" data-testid="voice-call-end">
        <VoiceCallSummary call={call} onCallAgain={onCallAgain} endingCopy={endingCopy} />
      </div>
    </div>
  );
}
