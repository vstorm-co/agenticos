"use client";

import { Fragment, memo, useMemo, type ReactNode } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useLocale, useTranslations } from "next-intl";

import { useAgents } from "@/hooks";
import { useBlockedIds } from "@/hooks/use-moderation";
import { appLinkFromChat } from "@/lib/app-return";
import { consoleLink, pointAt } from "@/lib/assistant-highlight";
import { toolLabel } from "@/lib/tool-catalog";
import { canonicalParts, mergeToolCall } from "@/lib/turn-timeline";
import { buildAssistantParts } from "@/lib/conversation-to-chat";
import { dayLabel, startsAStretch } from "@/lib/day-separator";
import type { AskedBefore } from "@/components/datasets/follows-on";
import type { ChatMessage, TurnUsage, Delegation, ToolCall, MessagePart } from "@/types";
import type { PinnedPrompts } from "./chat-container";
import { eventRun, RoomEventLine } from "@/components/rooms/room-event-line";
import { MessageItem } from "./message-item";
import { ReadFaces, readersByMessage } from "@/components/rooms/read-by";
import { ThreadLink, useRoomThreads, type RoomThreads } from "./room-threads";
import { RunFailedNotice } from "./run-failed-notice";
import { WorkFold } from "./work-fold";

interface MessageListProps {
  /** A thread renders its root separately. Continue the same stretch into its replies. */
  previousTimestamp?: Date;
  /** And the question the first of them answers, when the root asks one. */
  question?: string;
  messages: ChatMessage[];
  delegations?: Delegation[];
  onRegenerate?: (messageId: string) => void;
  /** Fork the conversation at this answer; absent where the reader may not (#2762). */
  onFork?: (messageId: string) => void;
  forkingMessageId?: string | null;
  /** The test panel's pinned questions; a question here can be pinned or taken off. */
  pins?: PinnedPrompts;
}

/**
 * Whether this message continues the turn above it rather than starting one.
 *
 * One run can leave several assistant messages. It parks on an approval, somebody
 * decides, it runs again - and each segment is written as it happens, because
 * folding it back into the message before it would rewrite a turn somebody has
 * already read. That is right for the transcript and wrong on screen: one run
 * drew three avatars and three agent names down the page, which reads as three
 * agents answering one question.
 *
 * So consecutive assistant messages of the same run are drawn as one turn - the
 * avatar and the name once, at the top. Consecutive is part of the rule, not an
 * optimisation: a user message between two segments means the person said
 * something in between, and the turn genuinely restarts there.
 *
 * Two ids answer "same turn", and both are needed. `runId` is the stored one,
 * which every row of a reloaded transcript carries. A turn still streaming has
 * none - the row does not exist yet - and the client stamps `groupId` instead,
 * cleared when the turn ends. Grouping on `runId` alone therefore worked after a
 * reload and never while anybody was watching it happen, which is when a run that
 * segments looks like three agents answering: measured on a four-segment turn,
 * 32px of padding between each pair and an avatar on every one.
 *
 * The stored id wins where both have it. Neither recorded never groups: it is
 * "not recorded", not "its own run", and guessing from adjacency would fold two
 * unrelated answers into one turn.
 */
export function continuesTurn(messages: ChatMessage[], index: number): boolean {
  const message = messages[index];
  const previous = messages[index - 1];
  if (message === undefined || previous === undefined) return false;
  if (message.role !== "assistant" || previous.role !== "assistant") return false;
  if (message.runId !== undefined && previous.runId !== undefined) {
    return message.runId === previous.runId;
  }
  return message.groupId !== undefined && message.groupId === previous.groupId;
}

/**
 * Whether this question's run failed before it stored any answer.
 *
 * A run that fails after writing something leaves an assistant message, and the
 * notice goes under that. One that fails first leaves only the question, which a
 * reloaded chat drew with nothing under it.
 */
export function failedUnanswered(messages: ChatMessage[], index: number): boolean {
  const message = messages[index];
  return (
    message?.role === "user" &&
    message.runFailed === true &&
    messages[index + 1]?.role !== "assistant"
  );
}

/**
 * The transcript with the turn its last question is waiting on.
 *
 * A chat opened while its agent works shows the work only once the live stream
 * is attached. Until then the saved question is all there is, so its turn stands
 * under it as it will once the frames arrive: the agent, and the last step it took.
 */
export function withLiveTurn(messages: ChatMessage[]): ChatMessage[] {
  const asked = messages.at(-1);
  if (!asked?.runLive) return messages;
  const id = `live-${asked.runId ?? asked.id}`;
  return [
    ...messages,
    {
      id,
      role: "assistant",
      content: "",
      timestamp: asked.runStartedAt ?? asked.timestamp,
      conversationId: asked.conversationId,
      agentId: asked.agentId ?? messages.findLast((m) => m.role === "assistant")?.agentId,
      runId: asked.runId,
      isStreaming: true,
      parts: asked.runStepNames?.map((name, step) => ({
        id: `${id}-${step}`,
        type: "tool",
        toolCall: { id: `${id}-${step}`, name, args: {}, status: "completed" },
      })),
    },
  ];
}

/**
 * The transcript while its last turn goes on out of this tab's sight: a dropped
 * connection, or a chat come back to. The turn is still being written, so it is
 * drawn that way until its stream or its saved answer is back.
 */
export function withMissingTurn(messages: ChatMessage[]): ChatMessage[] {
  const last = messages.at(-1);
  if (last?.role === "user") return [...messages.slice(0, -1), { ...last, runLive: true }];
  if (last?.socketDropped) return [...messages.slice(0, -1), { ...last, isStreaming: true }];
  return messages;
}

/** Whether the turn ends here, so the time and the cost belong under this message. */
export function endsTurn(messages: ChatMessage[], index: number): boolean {
  return !continuesTurn(messages, index + 1);
}

/** One chronological timeline per adjacent run, without rewriting stored messages.
 * Progress text stays beside its tools, and the last segment supplies the answer.
 */
export function coalesceActivity(
  messages: ChatMessage[],
  threadRoots?: ReadonlySet<string>,
  join = joinSegments,
): ChatMessage[] {
  const result: ChatMessage[] = [];
  let start = 0;
  for (const [index, message] of messages.entries()) {
    if (
      !message.files?.length &&
      !message.fileIds?.length &&
      !threadRoots?.has(message.id) &&
      !message.replyTo &&
      message.agentId === messages[index + 1]?.agentId &&
      continuesTurn(messages, index + 1)
    )
      continue;
    result.push(start === index ? message : join(messages.slice(start, index + 1), message));
    start = index + 1;
  }
  return result;
}

// Merge each invocation once. Rebuilding the entire prefix at every approval
// made rendering a streaming answer quadratic in its number of segments.
function joinSegments(segments: ChatMessage[], last: ChatMessage): ChatMessage {
  const calls = new Map<string, ToolCall>();
  const parts = new Map<string, MessagePart>();
  const thinking: string[] = [];
  const first = segments[0] ?? last;
  let runStartedAt: ChatMessage["runStartedAt"];
  let runDurationMs: ChatMessage["runDurationMs"];
  let usage: ChatMessage["usage"];
  let fileSource: ChatMessage["fileSource"];
  for (const message of segments) {
    for (const call of message.toolCalls ?? []) {
      const existing = calls.get(call.id);
      calls.set(call.id, existing ? mergeToolCall(existing, call) : call);
    }
    const ordered =
      message.parts ??
      buildAssistantParts(message.toolCalls ?? [], message.content, message.id, message.thinking);
    for (const part of ordered)
      parts.set(part.id, { ...part, sourceMessageId: part.sourceMessageId ?? message.id });
    if (message.thinking) thinking.push(message.thinking);
    runStartedAt ??= message.runStartedAt;
    runDurationMs = message.runDurationMs ?? runDurationMs;
    usage = message.usage ?? usage;
    fileSource = message.fileSource ?? fileSource;
  }
  return {
    ...last,
    renderKey: first.renderKey ?? first.id,
    timestamp: first.timestamp,
    fileSource,
    runStartedAt,
    runDurationMs,
    usage,
    toolCalls: [...calls.values()],
    parts: canonicalParts(
      [...parts.values()].map((part) =>
        part.toolCall ? { ...part, toolCall: calls.get(part.toolCall.id) ?? part.toolCall } : part,
      ),
    ),
    thinking: thinking.join("\n\n") || undefined,
  };
}

// A token replaces the live message. Previously every completed, multi-part
// turn also got a new object, defeating MessageItem's memoization. Keep one
// projection per final segment, checking earlier segments for edits too.
function createTurnJoiner() {
  const cache = new WeakMap<ChatMessage, { segments: ChatMessage[]; turn: ChatMessage }>();
  return (segments: ChatMessage[], last: ChatMessage): ChatMessage => {
    const saved = cache.get(last);
    if (
      saved &&
      saved.segments.length === segments.length &&
      segments.every((segment, index) => segment === saved.segments[index])
    )
      return saved.turn;
    const turn = joinSegments(segments, last);
    cache.set(last, { segments, turn });
    return turn;
  };
}

interface MessageLayout {
  message: ChatMessage;
  groupPosition?: "first" | "middle" | "last" | "single";
  continuesTurn: boolean;
  endsTurn: boolean;
  turnUsage?: TurnUsage;
  request?: string;
  asked?: AskedBefore;
}

/** Prepare transcript-wide relationships once per update, in linear time.
 * Usage is a run's latest cumulative figure, and the nearest user message owns
 * the request even when it contains only a file. Group positions also include
 * nonadjacent segments, while turn continuation still requires adjacency.
 */
export function layoutMessages(messages: ChatMessage[], question?: string): MessageLayout[] {
  const groups = new Map<string, number[]>();
  messages.forEach((message, index) => {
    if (!message.groupId) return;
    const indices = groups.get(message.groupId);
    if (indices) indices.push(index);
    else groups.set(message.groupId, [index]);
  });
  const positions = new Map<number, MessageLayout["groupPosition"]>();
  groups.forEach((indices) => {
    indices.forEach((index, position) => {
      positions.set(
        index,
        indices.length === 1
          ? "single"
          : position === 0
            ? "first"
            : position === indices.length - 1
              ? "last"
              : "middle",
      );
    });
  });
  let usage: TurnUsage | undefined;
  let asked: AskedBefore | undefined =
    question === undefined ? undefined : { question, earlier: false };
  return messages.map((message, index) => {
    const continues = continuesTurn(messages, index);
    const ends = endsTurn(messages, index);
    usage = message.usage ?? (continues ? usage : undefined);
    if (message.role === "user")
      asked = {
        question: message.content,
        earlier: index > 0 || question !== undefined,
        by: message.sender?.name,
      };
    return {
      message,
      groupPosition: positions.get(index),
      continuesTurn: continues,
      endsTurn: ends,
      turnUsage: usage,
      request: message.role === "assistant" && ends ? asked?.question || undefined : undefined,
      asked: message.role === "assistant" ? asked : undefined,
    };
  });
}

export function useChatTurns(messages: ChatMessage[], threadRoots?: ReadonlySet<string>) {
  const join = useMemo(() => createTurnJoiner(), []);
  return useMemo(
    () => coalesceActivity(messages, threadRoots, join),
    [messages, threadRoots, join],
  );
}

export function MessageList(props: MessageListProps) {
  const turns = useChatTurns(props.messages);
  return <TurnList {...props} messages={turns} />;
}

export const TurnList = memo(function TurnList(props: MessageListProps) {
  const room = useRoomThreads();
  return room ? <RoomTurns {...props} room={room} /> : <Transcript {...props} />;
});

const ROOM_GROUP_GAP_MS = 5 * 60 * 1000;

// Share only the heading. Joining the messages would also join their actions,
// reactions and links. A revealed blocked post must still identify its author.
function RoomTurns({ room, ...props }: MessageListProps & { room: RoomThreads }) {
  const blocked = useBlockedIds();
  const followUps = props.messages.map((message, index) => {
    const previous = props.messages[index - 1];
    const sender = message.sender?.user_id;
    if (
      message.role !== "user" ||
      previous?.role !== "user" ||
      // The line stands between them, so the name is said again under it.
      room.firstUnread === message.id ||
      !sender ||
      sender !== previous.sender?.user_id ||
      blocked.has(sender) ||
      previous.senderGone ||
      message.senderGone ||
      previous.roomRemoved ||
      message.roomRemoved ||
      previous.runFailed ||
      previous.replyTo?.messageId !== message.replyTo?.messageId ||
      message.replyTo?.quoted ||
      (room.open && room.replies(previous.id).length > 0)
    )
      return false;
    const gap = message.timestamp.getTime() - previous.timestamp.getTime();
    return (
      gap >= 0 &&
      gap <= ROOM_GROUP_GAP_MS &&
      message.timestamp.toDateString() === previous.timestamp.toDateString()
    );
  });
  const readers = useMemo(
    () => (room.readers ? readersByMessage(props.messages, room.readers) : undefined),
    [props.messages, room.readers],
  );
  return (
    <Transcript
      {...props}
      followUps={followUps}
      firstUnread={room.firstUnread}
      afterMessage={(message) => {
        const read = readers?.get(message.id);
        return read && <ReadFaces readers={read} onOpen={() => room.onReaders?.(message)} />;
      }}
    />
  );
}

function Transcript({
  messages: saved,
  followUps,
  previousTimestamp,
  question,
  delegations,
  onRegenerate,
  onFork,
  forkingMessageId = null,
  pins,
  firstUnread,
  afterMessage,
}: MessageListProps & {
  followUps?: boolean[];
  firstUnread?: string | null;
  /** What a room draws under a message, in the main column alone. */
  afterMessage?: (message: ChatMessage) => ReactNode;
}) {
  const t = useTranslations("chat");
  const tTools = useTranslations("chat.tools");
  // Agents are resolved here rather than stamped onto the message, so a renamed
  // agent is labelled by its current name and a new picture appears on old
  // turns. The query is the one the agent picker already made, so this costs a
  // cache read. Archived agents are included: a conversation that an agent took
  // part in before it was retired still has to say who answered.
  const { agents } = useAgents({ includeArchived: true });
  const byId = useMemo(() => new Map(agents.map((agent) => [agent.id, agent])), [agents]);
  const router = useRouter();
  // Only a room groups its messages by who wrote them.
  const inRoom = followUps !== undefined;
  // A room says who is at work in its own bar.
  const messages = useMemo(() => (inRoom ? saved : withLiveTurn(saved)), [inRoom, saved]);

  const layout = useMemo(() => layoutMessages(messages, question), [messages, question]);

  // Only allow regenerating the most recent assistant message - older ones
  // would diverge the transcript in a confusing way.
  const lastAssistantIndex = (() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i]?.role === "assistant") return i;
    }
    return -1;
  })();
  const lastAssistantId = messages[lastAssistantIndex]?.id;
  const regenerateLast = useMemo(() => {
    if (onRegenerate === undefined || lastAssistantId === undefined) return undefined;
    return () => onRegenerate(lastAssistantId);
  }, [onRegenerate, lastAssistantId]);
  const timestamps = messages.map((message) => message.timestamp);
  const now = new Date();

  // "Show me" (#2301): a console link an agent wrote opens that page in the
  // console and points at the control its `?highlight=` names, as the
  // Architect's links do - rather than reloading the whole app.
  const onClickCapture = (event: React.MouseEvent) => {
    const anchor = (event.target as Element).closest("a");
    const href = anchor?.getAttribute("href");
    const link = consoleLink(
      href
        ? appLinkFromChat(
            href,
            window.location.pathname + window.location.search,
            window.location.origin,
          )
        : null,
      window.location.origin,
    );
    if (link === null) return;
    event.preventDefault();
    router.push(appLinkFromChat(link.path, window.location.pathname + window.location.search));
    if (link.anchor) void pointAt(link.anchor, link.path);
  };

  return (
    <div className="space-y-0" onClickCapture={onClickCapture}>
      {layout.map(({ message, ...row }, index) => (
        <Fragment key={message.renderKey ?? message.id}>
          {/* Never inside a turn: a run that crossed midnight is still one answer. */}
          {!row.continuesTurn &&
            !message.roomEvent &&
            startsAStretch(timestamps, index, previousTimestamp, inRoom ? Infinity : undefined) && (
              <DaySeparator at={message.timestamp} now={now} ruled={inRoom} />
            )}
          {firstUnread === message.id && <UnreadLine />}
          {message.roomEvent ? (
            <RoomEventLine messages={eventRun(messages, index) ?? []} />
          ) : message.roomRemoved ? (
            <p
              data-message-id={message.id}
              className="text-muted-foreground py-3 ps-11 text-sm italic"
            >
              {t("input.removed")}
            </p>
          ) : (
            <MessageItem
              message={message}
              delegations={index === lastAssistantIndex ? delegations : undefined}
              agent={message.agentId ? byId.get(message.agentId) : undefined}
              groupPosition={row.groupPosition}
              roomFollowUp={followUps?.[index]}
              roomFollowed={followUps?.[index + 1]}
              continuesTurn={row.continuesTurn}
              endsTurn={row.endsTurn}
              turnUsage={row.turnUsage}
              pins={pins}
              agents={agents}
              question={row.asked?.question}
              earlier={row.asked?.earlier}
              askedBy={row.asked?.by}
              request={pins ? undefined : row.request}
              onFork={onFork}
              forkingMessageId={forkingMessageId}
              latest={index === lastAssistantIndex && !message.isStreaming}
              onRegenerate={
                onRegenerate && index === lastAssistantIndex && !message.isStreaming
                  ? regenerateLast
                  : undefined
              }
            />
          )}
          <ThreadLink message={message} agents={byId} />
          {afterMessage?.(message)}
          {index === messages.length - 1 &&
            message.role === "user" &&
            !message.runLive &&
            !!message.runStepNames?.length && (
              // Its process died: what it had done is all that is left of the turn.
              <div className="chat-agent-reply pb-1">
                <WorkFold steps={message.runStepNames.length} durationMs={null} failed>
                  <ol className="text-muted-foreground space-y-1.5 px-2 text-sm">
                    {message.runStepNames.map((name, step) => (
                      <li key={step}>{toolLabel(name, tTools)}</li>
                    ))}
                  </ol>
                </WorkFold>
              </div>
            )}
          {failedUnanswered(messages, index) && (
            <div className="chat-agent-reply pb-3">
              <RunFailedNotice
                error={message.runError}
                answered={false}
                runId={message.runId}
                onRetry={
                  onRegenerate && index === messages.length - 1
                    ? () => onRegenerate(message.id)
                    : undefined
                }
              />
            </div>
          )}
        </Fragment>
      ))}
    </div>
  );
}

/** Over the first message the reader has not seen yet. */
function UnreadLine() {
  const t = useTranslations("rooms");
  return (
    <div
      role="separator"
      aria-label={t("newMessages")}
      data-first-unread
      className="flex items-center gap-3 py-2"
    >
      <span className="bg-brand h-px flex-1" />
      <span className="bg-brand text-brand-foreground rounded-full px-2 text-xs leading-5 font-semibold">
        {t("newMessages")}
      </span>
    </div>
  );
}

/**
 * Where the transcript picks up again - a new day, or after a pause: the day and the time,
 * centred. A room rules a line across under the day alone.
 */
function DaySeparator({ at, now, ruled }: { at: Date; now: Date; ruled: boolean }) {
  const t = useTranslations("chat.days");
  const locale = useLocale();
  if (ruled)
    return (
      <div role="separator" className="flex items-center gap-3 py-3">
        <span className="bg-border h-px flex-1" />
        <span className="text-foreground/80 rounded-full border px-3 text-xs leading-6 font-medium first-letter:uppercase">
          {dayLabel(at, now, locale, t)}
        </span>
        <span className="bg-border h-px flex-1" />
      </div>
    );
  return (
    <div role="separator" className="flex justify-center py-3">
      <span className="text-muted-foreground text-xs font-medium tabular-nums">
        {dayLabel(at, now, locale, t)}{" "}
        {at.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}
      </span>
    </div>
  );
}
