"use client";

import { Badge } from "@/components/ui/badge";
import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { toolLookupName } from "@/lib/tool-identity";

import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChartNoAxesColumn, Lightbulb, UserRound } from "lucide-react";
import { BubbleVoiceProvider, personBubble, useBubbleVoice } from "./chat-bubble";
import { useTranslations } from "next-intl";

import { useSmoothText } from "@/hooks/use-smooth-text";
import { useToolStep } from "@/hooks/use-tool-step";
import { ServiceMarks } from "./service-mark";
import { BROWSER_TOOLS, DESKTOP_TOOLS } from "@/lib/browse";
import { makingMedia, TurnProducedOutputs, producedCalls } from "./turn-produced-outputs";
import type { TurnFileSource } from "@/types/chat";
import {
  settleText,
  groupWorkParts,
  isQuestionRun,
  runsOf,
  type PartRun,
} from "@/lib/turn-timeline";
export { runsOf } from "@/lib/turn-timeline";
export type { PartRun } from "@/lib/turn-timeline";
import { draftOf } from "@/lib/drafts";
import { isVisualTool } from "@/lib/visuals";
import { cn } from "@/lib/utils";
import { useInChatScope } from "@/stores/chat-scope-context";
import type { DelegateRef } from "@/lib/delegations";
import type { McpServerRef, ToolStep } from "@/lib/tool-steps";
import { joinMessage } from "@/lib/send-motion";
import type { MessagePart, MessageReply, SteerSender, ToolCall } from "@/types";
import type { Mentionable } from "@/types/mention";
import { AgentSteps } from "./agent-step";
import { AnswerPart } from "./answer-context";
import { TurnDrafts } from "./draft-card";
import { TurnMcpApps } from "./mcp-app-frame";
import { TurnBrowses } from "./browser-card";
import { TurnFileLinks } from "./turn-file-links";
import { withoutLeadingRule } from "@/lib/markdown-text";
import { useMainChat } from "./main-chat-context";
import { MarkdownContent } from "./markdown-content";
import { RichText } from "./mention-chip";
import { ToolCallCard } from "./tool-call-card";
import { ToolGroup } from "./tool-group";
import { PhoneCallCard } from "@/components/phone/phone-call-card";
import { ModelSetupCard } from "./model-setup-card";
import { WorkflowRunCard } from "./workflow-run-card";
import { TurnVisuals } from "./visual-panel";
import { ChartMessage, parseChartResult, warmChart } from "./chart-message";
import { ChartSkeleton } from "./chart-skeleton";
import { PersonFace } from "./person-face";
import { useRoomThreads } from "./room-threads";
import { useSteerAuthor } from "./use-steer-author";
import { YouFace } from "./you-face";
import { ReplyQuote } from "./reply-quote";
import { reasoningHeadline, useTurnElapsed, WorkFold } from "./work-fold";
import { stagesOf, WorkStageRow } from "./work-stages";
import { workOutcome } from "./work-outcome";
import { useQuestionInteraction } from "./question-interaction";
import { QuestionTurnCard } from "./question-turn-card";

/**
 * A turn's body: its reasoning, its work and its words, in the order they arrived.
 *
 * Extracted out of `MessageItem` so the hosted page renders the *same* turn rather
 * than a second interpretation of one. The page had its own: a `whitespace-pre-wrap`
 * bubble for the answer, an italic paragraph for the reasoning and a bare label per
 * tool call - which is three renderers to keep in step with these, and the #144
 * defect waiting to happen again.
 *
 * What stayed in `MessageItem` is everything about being a *member*: the avatar and
 * the account behind it, the agent's name and version, the cost, the rating buttons,
 * regenerate, the sources panel and the attachments a signed-in reader may open.
 * None of it belongs on a public page, which is the whole reason the split falls
 * here.
 *
 * `mcpServers` is passed rather than fetched, and that is what makes the component
 * usable on both surfaces: the servers turn `linear_create_issue` into
 * "Linear · Create issue", and reading them from the API inside the step would be
 * two authenticated queries on a page where nobody is signed in - and there is no
 * query client on that route to run them.
 */
export function TurnParts({
  parts,
  isStreaming,
  isUser,
  mcpServers,
  agents = [],
  onCiteClick,
  startedAt,
  durationMs,
  stopped = false,
  failed = false,
  waitingFor,
  allowSetupActions = false,
  messageId,
  messageSaved = false,
  fileSource,
}: {
  messageId?: string;
  /** The call rows exist; final_result alone does not establish persistence. */
  messageSaved?: boolean;
  fileSource?: TurnFileSource;
  /** Private configuration actions are opt-in; shared transcripts remain read-only. */
  allowSetupActions?: boolean;
  parts: MessagePart[];
  isStreaming: boolean;
  isUser: boolean;
  /** The organization's MCP connections, or empty where the caller has none to offer. */
  mcpServers: McpServerRef[];
  /** The agents the reader can see, for naming a delegate; empty on a public page. */
  agents?: readonly DelegateRef[];
  onCiteClick?: (index: number) => void;
  /** When the turn began, which a live turn counts its working time from. */
  startedAt?: Date;
  /** How long the run took, for a reloaded turn; absent where it is not known. */
  durationMs?: number;
  /** The run was stopped part-way, so its work ends without an answer or a "Done". */
  stopped?: boolean;
  failed?: boolean;
  /** Includes a delegate paused outside the parent's own tool parts. */
  waitingFor?: "approval" | "answer";
}) {
  const interaction = useQuestionInteraction();
  const runs = runsOf(
    !isUser && (stopped || failed) ? settleText(parts, "", "partial", messageId ?? "") : parts,
  );
  // A saved turn in the person's own chat; a shared transcript and a live turn stay read-only.
  const draftConversation =
    allowSetupActions && messageSaved && !isStreaming && fileSource?.kind === "conversation"
      ? fileSource.id
      : undefined;
  const waiting =
    waitingFor === "answer"
      ? "awaiting_answer"
      : waitingFor === "approval"
        ? "awaiting_approval"
        : parts.some((part) => part.toolCall?.status === "awaiting_answer")
          ? "awaiting_answer"
          : parts.some((part) => part.toolCall?.status === "awaiting_approval")
            ? "awaiting_approval"
            : undefined;
  const elapsed = useTurnElapsed(startedAt, isStreaming && !waiting);
  const tTools = useTranslations("chat.tools");
  const tSteps = useTranslations("chat.steps");
  const stepOf = useToolStep(mcpServers);
  const hasQuestion =
    (interaction !== null && interaction.messageId === messageId) ||
    runs.some(
      (run) => isQuestionRun(run) || (run.kind === "other" && run.part.type === "ask_user"),
    );
  // What the agent is doing now: the last thing it did, until the next begins. A
  // thought in between says so only where nothing has been done yet.
  const latest = parts.at(-1);
  const acted = parts.findLast((part) => part.toolCall)?.toolCall;
  const heading = latest?.type === "thinking" ? reasoningHeadline(latest.content) : null;
  const acting = acted && stepOf(acted, false);
  const activity =
    heading ??
    (acting ? stepLine(acting) : latest?.type === "thinking" ? tSteps("thinking") : undefined);
  const stages = (run: Extract<PartRun, { kind: "tools" }>) =>
    stagesOf(
      run.parts.map((part) => part.toolCall!),
      (call) => stepOf(call, true).kind,
    );
  // A browse is shown in the turn whether or not the steps around it fold:
  // inside a folded run it would be a live browser nobody can see is running.
  const stepCard = (call: ToolCall) => (
    <ToolCallCard key={call.id} toolCall={call} mcpServers={mcpServers} agents={agents} />
  );
  const render = (run: PartRun, visuals = true, afterWork = false, bareThinking = false) =>
    isQuestionRun(run) && run.kind === "tools" ? (
      <QuestionTurnCard
        key={run.parts[0].toolCall!.id}
        calls={run.parts.flatMap((part) => (part.toolCall ? [part.toolCall] : []))}
        interaction={
          interaction?.toolCallIds.some((id) => run.parts.some((part) => part.toolCall?.id === id))
            ? interaction
            : undefined
        }
      />
    ) : run.kind === "tools" && !visuals && stages(run).length > 0 ? (
      <div key={run.parts[0].id} className="w-full">
        {stages(run).map((stage) => (
          <WorkStageRow key={stage.calls[0]!.id} stage={stage} mcpServers={mcpServers}>
            <AgentSteps showAll>{stage.calls.map(stepCard)}</AgentSteps>
          </WorkStageRow>
        ))}
      </div>
    ) : run.kind === "tools" ? (
      <div key={run.parts[0].id} className="w-full">
        <ToolGroup
          collapsible={
            visuals ||
            (run.parts.length >= 3 &&
              run.parts.every(
                (p) =>
                  p.toolCall?.status === "completed" &&
                  toolLookupName(p.toolCall) === toolLookupName(run.parts[0].toolCall!),
              ))
          }
          calls={run.parts.map((part) => part.toolCall!)}
          mcpServers={mcpServers}
        >
          <AgentSteps showAll>{run.parts.map((part) => stepCard(part.toolCall!))}</AgentSteps>
        </ToolGroup>
        {visuals && <TurnVisuals calls={visualCalls([run])} />}
        {visuals && <TurnDrafts calls={draftCalls([run])} conversationId={draftConversation} />}
      </div>
    ) : run.part.phase === "partial" && run.isLast ? (
      <PartialText
        key={run.part.id}
        text={run.content}
        onCiteClick={onCiteClick}
        sourceMessageId={run.part.sourceMessageId ?? messageId}
      />
    ) : run.part.type === "thinking" ? (
      <ThinkingBlock
        key={run.part.id}
        text={run.content}
        bare={bareThinking}
        // The block still taking deltas, not every block in a streaming
        // turn: the orb marks where the thinking is arriving, and a turn
        // that thought twice would otherwise show two of them.
        isStreaming={isStreaming && run.isLast}
      />
    ) : run.part.type === "model_setup" ? (
      allowSetupActions && messageId ? (
        <ModelSetupCard key={run.part.id} agentId={run.part.setupAgentId} messageId={messageId} />
      ) : null
    ) : run.part.type === "steer" ? (
      <SteerBlock key={run.part.id} text={run.content} by={run.part.steeredBy} />
    ) : run.part.type === "phone_call" && run.part.phoneCallId ? (
      <PhoneCallCard key={run.part.id} callId={run.part.phoneCallId} />
    ) : run.part.type === "workflow_run" && run.part.workflowRun ? (
      <WorkflowRunCard key={run.part.id} run={run.part.workflowRun} />
    ) : run.part.type === "ask_user" ? (
      <QuestionTurnCard
        key={run.part.id}
        calls={[]}
        askedBy={run.part.askedBy}
        answered={(run.questionParts ?? [run.part]).map((part) => ({
          header: part.askedBy ?? "",
          question: part.question ?? "",
          answer: part.answer === "(skipped)" ? [] : part.answer ? [part.answer] : null,
        }))}
      />
    ) : (
      <AnswerPart key={run.part.id} value={runs.indexOf(run)}>
        <TextBubble
          text={run.content}
          showCursor={isStreaming && run.isLast}
          isUser={isUser}
          onCiteClick={onCiteClick}
          afterWork={afterWork}
          sourceMessageId={run.part.sourceMessageId ?? messageId}
        />
      </AnswerPart>
    );

  const active = !failed && (isStreaming || waiting !== undefined);
  const browserCalls = browseCalls(runs);
  // What the agent says between its steps stays where it was said while it works;
  // once the answer comes, all of it folds into the one line over that answer.
  // Ambiguous legacy transcripts are kept intact.
  const groups = groupWorkParts(runs, {
    foldProgress:
      !isUser &&
      (stopped ||
        failed ||
        parts.some((p) => p.phase === "final") ||
        (!active && browserCalls.length > 0)),
  });
  const workCount = groups.filter((group) => group.kind === "work").length;
  const lastWork = groups.findLast((group) => group.kind === "work");
  const firstBrowserWork = groups.find(
    (group) => group.kind === "work" && browseCalls(group.runs).length > 0,
  );
  // Tab selection spans narration and reasoning groups. Resolve the whole turn
  // in one stable location so a later page updates its card instead of copying it.
  const outputIds = new Set(
    producedCalls(
      runs.flatMap((run) =>
        run.kind === "tools"
          ? run.parts.flatMap((part) => (part.toolCall ? [part.toolCall] : []))
          : [],
      ),
    ).map((call) => call.id),
  );
  const rendered = groups.flatMap((group, index) => {
    if (group.kind === "visible") {
      return render(group.run, true, groups[index - 1]?.kind === "work");
    }
    const latestWork = group === lastWork;
    const live = latestWork && active && (waiting !== undefined || index === groups.length - 1);
    const first = group.runs[0];
    const steps = group.runs.reduce(
      (count, run) => count + (run.kind === "tools" ? run.parts.length : 0),
      0,
    );
    const groupCalls = group.runs.flatMap((run) =>
      run.kind === "tools"
        ? run.parts.flatMap((part) => (part.toolCall ? [part.toolCall] : []))
        : [],
    );
    // A turn that only thought and then answered leaves no line behind: the
    // answer is what came of it, and "Thought for 3s" over it said nothing the
    // answer does not. While it thinks, the line says what about.
    if (steps === 0 && !live && !(latestWork && (stopped || failed))) return [];
    const charts = chartCalls(group.runs, isStreaming);
    const outputs = groupCalls.filter(
      (call) => outputIds.has(call.id) || (isStreaming && makingMedia(call)),
    );
    const visuals = visualCalls(group.runs);
    const drafts = draftCalls(group.runs);
    // What the work made stands beside its fold, not in it, each under a key of
    // its own: the folds join into one when the answer comes, and a card inside
    // one of them was drawn anew, blinking, at that moment.
    return [
      <div
        key={first.kind === "tools" ? first.parts[0].toolCall!.id : first.part.id}
        data-chat-anchor={first.kind === "tools" ? first.parts[0].toolCall!.id : first.part.id}
        className="space-y-2"
      >
        <WorkFold
          steps={steps}
          durationMs={(workCount === 1 || live) && !hasQuestion ? (durationMs ?? elapsed) : null}
          stopped={latestWork && stopped}
          failed={latestWork && failed}
          running={live && isStreaming && !waiting}
          activity={live ? activity : undefined}
          marks={
            <ServiceMarks
              steps={
                live
                  ? acting && !heading
                    ? [acting]
                    : []
                  : groupCalls.map((call) => stepOf(call, true))
              }
            />
          }
          outcome={live ? null : workOutcome(groupCalls, tSteps, tTools, mcpServers)}
          waiting={live && !(hasQuestion && waiting === "awaiting_answer") ? waiting : undefined}
        >
          {/* A fold of thoughts alone is already labelled "Thought about it":
              opening it shows them, not a second row saying the same. Among
              steps each thought keeps its own closed row, so a long one does
              not bury the steps around it. */}
          {group.runs.map((run) => render(run, false, false, steps === 0))}
        </WorkFold>
      </div>,
      group === firstBrowserWork && <TurnBrowses key="browses" calls={browserCalls} />,
      charts.length > 0 && <TurnCharts key={`charts-${charts[0]!.id}`} calls={charts} />,
      outputs.length > 0 && (
        <TurnProducedOutputs
          key={`outputs-${outputs[0]!.id}`}
          calls={outputs}
          fileSource={fileSource}
          live={live && isStreaming}
        />
      ),
      visuals.length > 0 && <TurnVisuals key={`visuals-${visuals[0]!.id}`} calls={visuals} />,
      drafts.length > 0 && (
        <TurnDrafts
          key={`drafts-${drafts[0]!.id}`}
          calls={drafts}
          conversationId={draftConversation}
        />
      ),
    ];
  });
  // MCP Apps pages come after the answer, not between its steps and its text: the
  // answer reads as the page's caption, and a tall dashboard does not push the
  // text a screen down. Once the turn is saved, which is when a page can be read.
  rendered.push(
    <TurnMcpApps
      key="mcp-apps"
      calls={mcpAppCalls(runs)}
      messageId={messageId}
      saved={messageSaved && !isStreaming}
      mcpServers={mcpServers}
    />,
  );
  if (
    interaction &&
    interaction.messageId === messageId &&
    !runs.some(
      (run) =>
        isQuestionRun(run) &&
        run.kind === "tools" &&
        run.parts.some((part) => interaction.toolCallIds.includes(part.toolCall!.id)),
    )
  ) {
    rendered.push(<QuestionTurnCard key={interaction.id} calls={[]} interaction={interaction} />);
  }
  return (
    <TurnFileLinks
      calls={parts.flatMap((part) => (part.toolCall ? [part.toolCall] : []))}
      fileSource={fileSource}
    >
      {rendered}
    </TurnFileLinks>
  );
}

export const ThinkingBlock = memo(function ThinkingBlock({
  text,
  bare,
  isStreaming,
}: {
  text: string;
  /** Only the reasoning, for a fold whose own label already names it. */
  bare: boolean;
  isStreaming: boolean;
}) {
  const t = useTranslations("chat");
  if (bare) {
    return (
      <div className="text-muted-foreground border-border/70 ml-4 max-h-72 overflow-y-auto border-l pl-6 text-sm leading-relaxed">
        <MarkdownContent content={text} />
      </div>
    );
  }
  return (
    <NativeDisclosure className="group" open={false}>
      {/* A line, not a box. The reasoning is an aside on the way to an answer, and a
          bordered panel around it gives it more weight on the page than the answer
          itself - which is backwards, and was the loudest thing in every turn. */}
      <summary className="text-muted-foreground hover:text-foreground/80 flex min-h-8 cursor-pointer items-center gap-2 px-1.5 text-sm select-none">
        {/* A bulb, not the orb. The orb is the turn at work, and it sits on the
            line above while the turn runs - two of them stacked read as the same
            thing said twice. This row is an aside you can open, drawn like the
            steps beside it: its own mark in the same slot, then its name. */}
        <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
          <Lightbulb className="h-3.5 w-3.5" />
        </span>
        <span className={cn(isStreaming && "shimmer-text")}>{t("thoughtAboutIt")}</span>
      </summary>
      {/* Markdown, not a `<pre>`. Reasoning is written the way the answer is - the
          models that expose it head each block with `**Analyzing attached files**`
          and use lists inside them - so a monospaced block rendered the asterisks
          and the underscores literally, in a face that says "this is output"
          about the one part of a turn that is prose. Still the muted, smaller,
          scrollable aside it was; only the text is read properly now. */}
      <div className="text-muted-foreground border-border/70 mt-2 ml-4 max-h-72 overflow-y-auto border-l pl-6 text-sm leading-relaxed">
        <MarkdownContent content={text} />
      </div>
    </NativeDisclosure>
  );
});

function PartialText({
  text,
  onCiteClick,
  sourceMessageId,
}: {
  text: string;
  onCiteClick?: (index: number) => void;
  sourceMessageId?: string;
}) {
  const t = useTranslations("chat");
  const [expanded, setExpanded] = useState(false);
  const long = text.length > 360 || text.split("\n").length > 5;
  return (
    <div className="space-y-1">
      <p className="text-muted-foreground text-xs">{t("steps.partialText")}</p>
      <div className={cn(long && !expanded && "line-clamp-4")}>
        <TextBubble
          text={text}
          showCursor={false}
          isUser={false}
          onCiteClick={onCiteClick}
          sourceMessageId={sourceMessageId}
        />
      </div>
      {long && (
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground py-1 text-sm"
          data-partial-toggle
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? t("showLess") : t("showMore")}
        </button>
      )}
    </div>
  );
}

/**
 * What a person sent into the running task (#2087), drawn as their every other
 * message is - a filled bubble on the right, moved there from where it waited - at the point in
 * the turn where it reached the model; the text after it is the agent acting on
 * it. An aside saying "You added:" made the person's own words read as a note
 * the agent had taken.
 */
export function SteerBlock({ text, by }: { text: string; by?: SteerSender }) {
  const compact = useInChatScope();
  const { own, sender, name, unverified } = useSteerAuthor(by);
  // As with every message here: which words are theirs, a person sees without a name.
  const named = useRoomThreads() !== null || !own;
  const bubble = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => joinMessage(text, bubble.current!), [text]);
  return (
    <div className="flex flex-col items-end gap-2 py-2">
      {named && (
        <div className="flex flex-row-reverse items-center gap-2">
          <span
            className={cn(
              "flex shrink-0 items-center justify-center overflow-hidden rounded-full",
              compact ? "h-6 w-6" : "h-7 w-7",
            )}
          >
            {own ? (
              <YouFace />
            ) : sender ? (
              <PersonFace person={sender} className="h-full w-full text-[10px]" />
            ) : (
              <span className="bg-muted text-muted-foreground grid h-full w-full place-items-center">
                <UserRound className="h-3.5 w-3.5" aria-hidden />
              </span>
            )}
          </span>
          <span
            className={cn(
              "font-medium",
              compact ? "text-muted-foreground text-xs" : "text-foreground text-sm",
            )}
          >
            {name}
          </span>
          {unverified && (
            <Badge variant="outline" className="shrink-0">
              {unverified}
            </Badge>
          )}
        </div>
      )}
      {!named && <span className="sr-only">{name}</span>}
      <div ref={bubble} className="max-w-[85%]">
        <BubbleVoiceProvider value={{ kind: own ? "self" : "person" }}>
          <TextBubble text={text} showCursor={false} isUser />
        </BubbleVoiceProvider>
      </div>
    </div>
  );
}

/**
 * What was said, by whichever side said it.
 *
 * **Only the person gets a bubble.** An assistant turn is prose - headings, lists,
 * code, a table - and a rounded grey box around it makes every answer look like a
 * chat message from 2016: the fill fights the code blocks nested inside it, the
 * padding eats the width a table needs, and a turn made of three parts arrives as
 * three separate boxes with hairlines between them. Unwrapped, the answer is the
 * page, which is what every tool of this kind settled on. The user's message keeps
 * its bubble precisely because it is the short one, and the contrast is what makes a
 * long transcript scannable at all.
 */
export function TextBubble({
  text,
  showCursor,
  isUser,
  onCiteClick,
  mentions,
  afterWork = false,
  replyTo,
  replyAgents = [],
  unsettled,
  sourceMessageId,
}: {
  text: string;
  /** Words still being spoken, after `text` and greyed: they may yet change. */
  unsettled?: string;
  replyTo?: MessageReply;
  replyAgents?: readonly DelegateRef[];
  showCursor: boolean;
  isUser: boolean;
  onCiteClick?: (index: number) => void;
  /** What the person picked with `@`, shown where it sits in their text. */
  mentions?: readonly Mentionable[];
  /** It follows the turn's steps or thoughts, so it opens the answer. */
  afterWork?: boolean;
  /** The saved segment this text belongs to, when a run is drawn as one turn. */
  sourceMessageId?: string;
}) {
  const mainAnswer = useMainChat() && !isUser;
  const liveCode = mainAnswer && showCursor && /^ {0,3}(?:`{3,}|~{3,})/m.test(text);
  const visible = useSmoothText(text, showCursor && !isUser && !liveCode);
  // The narrow chat beside a page reads at the size of the page around it.
  const compact = useInChatScope();
  const voice = useBubbleVoice();
  // In a room a person's words are set on the page under their name, as a
  // message there is in Slack, with no bubble to say whose they are (#3902).
  if (isUser && voice?.kind === "room")
    return (
      <>
        {replyTo && <ReplyQuote reply={replyTo} agents={replyAgents} align="start" embedded />}
        <p
          data-message-text
          data-source-message-id={sourceMessageId}
          className="chat-answer-copy text-base break-words whitespace-pre-wrap"
        >
          <RichText text={text} mentions={mentions ?? []} />
        </p>
      </>
    );
  if (isUser) {
    // A panel rather than the inverted slab this was, where nothing says whose
    // words these are; in the console's chat they are a bubble that does. `bg-foreground` made the
    // question the brightest object on the page, louder than the answer under
    // it - which is backwards: the question is what somebody already knows they
    // asked. A fill of the ink at low strength rather than a hairline around a
    // fill three percent off the page: the shape holds in both themes without a
    // line drawn round it.
    return (
      <div
        className={cn(
          "relative",
          voice ? personBubble(voice) : ["rounded-2xl", personBubble(voice)],
          compact ? "px-3 py-1.5" : "px-3 py-2 sm:px-4 sm:py-3",
          replyTo && "max-w-[min(85%,28rem)] min-w-[min(100%,12rem)]",
        )}
      >
        {replyTo && <ReplyQuote reply={replyTo} agents={replyAgents} embedded />}
        <p
          data-message-text
          data-source-message-id={sourceMessageId}
          className={cn(
            "break-words whitespace-pre-wrap",
            compact
              ? "text-sm"
              : "text-[calc(0.9375rem*var(--chat-text-scale,1))] leading-relaxed font-normal",
          )}
        >
          <RichText text={text} mentions={mentions ?? []} />
          {unsettled && (
            <span data-unsettled className="text-muted-foreground">
              {text ? " " : ""}
              {unsettled}
            </span>
          )}
        </p>
      </div>
    );
  }

  return (
    <div
      data-message-text
      data-opens-answer={showCursor || undefined}
      data-source-message-id={sourceMessageId}
      className={cn(
        "prose-sm relative max-w-none leading-relaxed",
        compact ? "text-sm" : "chat-answer-copy text-base",
        // A little more air after the steps than between two rows of them: the
        // answer starts here, and set as tight as a step it read as one more.
        afterWork && !compact && "pt-1",
      )}
    >
      <MarkdownContent
        conversationAnswer={mainAnswer}
        content={afterWork ? withoutLeadingRule(visible) : visible}
        onCiteClick={onCiteClick}
        streaming={showCursor}
      />
    </div>
  );
}

/**
 * One stretch of a turn: a run of tool steps, or a single part of another kind.
 *
 * The two shapes are separate so the render has nothing to defend against - a run of
 * tools always has a first step, and a part of another kind always has the text that
 * earned it a run.
 */
/** A step in one line: what it does, and what to. */
function stepLine({ label, detail }: ToolStep): string {
  return detail && !label.includes(detail) ? `${label} · ${detail}` : label;
}

/** All browser operations in turn order, so the card tracks each tab's latest page. */
export function browseCalls(runs: PartRun[]): ToolCall[] {
  return runs.flatMap((run) =>
    run.kind === "tools"
      ? run.parts.flatMap((part) =>
          part.toolCall &&
          (BROWSER_TOOLS.has(toolLookupName(part.toolCall)) ||
            DESKTOP_TOOLS.has(toolLookupName(part.toolCall)))
            ? [part.toolCall]
            : [],
        )
      : [],
  );
}

/**
 * The calls that draw in these runs, in the order they were made. Like a browse,
 * a drawing is shown whether or not the steps around it fold: it is what the
 * turn produced, not a step of the work.
 */
/** The charts of a turn; while it is `live`, also the one being drawn, which holds its place. */
export function chartCalls(runs: PartRun[], live = false): ToolCall[] {
  return runs.flatMap((run) =>
    run.kind === "tools"
      ? run.parts.flatMap((part) =>
          part.toolCall &&
          toolLookupName(part.toolCall) === "create_chart" &&
          (part.toolCall.status === "completed" || (live && part.toolCall.status === "running"))
            ? [part.toolCall]
            : [],
        )
      : [],
  );
}

function TurnCharts({ calls }: { calls: ToolCall[] }) {
  return calls.map((call) => <TurnChart key={call.id} call={call} />);
}

const TurnChart = memo(function TurnChart({ call }: { call: ToolCall }) {
  const t = useTranslations("chat.tools");
  const spec = useMemo(() => parseChartResult(call.result), [call.result]);
  const drawing = call.status === "running";
  useEffect(() => {
    if (drawing) warmChart();
  }, [drawing]);
  if (drawing) {
    return (
      <div className="my-4">
        <ChartSkeleton title={typeof call.args.title === "string" ? call.args.title : undefined} />
      </div>
    );
  }
  return spec === null ? (
    <p className="text-muted-foreground border-border my-3 flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
      <ChartNoAxesColumn className="size-4 shrink-0" aria-hidden />
      {t("chartPreviewUnavailable")}
    </p>
  ) : (
    <div className="my-4">
      <ChartMessage spec={spec} />
    </div>
  );
});

export function visualCalls(runs: PartRun[]): ToolCall[] {
  return runs.flatMap((run) =>
    run.kind === "tools"
      ? run.parts.flatMap((part) =>
          part.toolCall && isVisualTool(toolLookupName(part.toolCall)) ? [part.toolCall] : [],
        )
      : [],
  );
}

/** The calls shown with an MCP Apps page in these runs, in the order they were made. */
export function mcpAppCalls(runs: PartRun[]): ToolCall[] {
  return runs.flatMap((run) =>
    run.kind === "tools"
      ? run.parts.flatMap((part) => (part.toolCall?.mcp_app ? [part.toolCall] : []))
      : [],
  );
}

/** The calls that write a draft in these runs, in the order they were made. */
export function draftCalls(runs: PartRun[]): ToolCall[] {
  return runs.flatMap((run) =>
    run.kind === "tools"
      ? run.parts.flatMap((part) =>
          part.toolCall && draftOf(part.toolCall) !== null ? [part.toolCall] : [],
        )
      : [],
  );
}
