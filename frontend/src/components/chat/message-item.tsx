"use client";

import type { Delegation } from "@/types";

import {
  memo,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";

import { ModelSetupReply } from "./model-setup-reply";
import { isMe, MentionChip } from "./mention-chip";
import { stillMentioned } from "@/lib/mentions";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { seedPastel } from "@/lib/avatar-blob";
import { cn } from "@/lib/utils";
import type { ChatMessage, ChatMessageFile, TurnUsage } from "@/types";
import type { Agent } from "@/types/agents";
import { accountName, namedAccount } from "@/lib/channel-account";
import { buildAssistantParts } from "@/lib/conversation-to-chat";
import { groupWorkParts } from "@/lib/turn-timeline";
import { runsOf, TextBubble, TurnParts } from "./turn-parts";
import type { PinnedPrompts } from "./chat-container";
import { useAnswerMood } from "@/hooks/use-answer-mood";
import { useOwnSession } from "@/hooks/use-own-session";
import { AnswerResults } from "./result-cards/answer-results";
import { MessageSources } from "./message-sources";
import { TurnDelegations } from "./turn-delegations";
import { PartialBadge } from "@/components/runs/partial-badge";
import { Badge } from "@/components/ui/badge";
import { PersonCardTrigger } from "@/components/people/person-card-trigger";
import { Presence } from "@/components/presence/presence";
import { PersonFace } from "./person-face";
import { ReplyQuote } from "./reply-quote";
import { MessageKeeps, MessageWords } from "@/components/rooms/message-keeps";
import { RoomLinks } from "./room-link-preview";
import { useRoomThreads } from "./room-threads";
import { YouFace } from "./you-face";
import { RatingButtons } from "./rating-buttons";
import { BlockedFold } from "./blocked-fold";
import { RunFailedNotice } from "./run-failed-notice";
import { useChatStore, useFilePreviewStore, useWorkingStore } from "@/stores";
import { useMcpToolServers } from "@/hooks";
import { ASK_ALL_OWNER_LOST_CONFIGURATION } from "@/hooks/use-saved-chat-controls";
import { useInChatScope } from "@/stores/chat-scope-context";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { AnswerContext } from "./answer-context";
import { FreshAnswer } from "./fresh-answer";
import { landMessage } from "@/lib/send-motion";
import { AgentPanelButton } from "./agent-panel-button";
import { Bot, Mic, MoreHorizontal, OctagonPause, Paperclip, Pause, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useAuthStore } from "@/stores";
import { getFileUrl } from "@/lib/file-api";
import { KeptImage } from "./kept-image";
import { isRenderSafeImage } from "@/lib/file-kinds";
import { FileCard, FileIcon } from "@/components/files";
import { extractSources, toolCallsOf } from "@/lib/chat-sources";
import { draftsOf, withDraftText } from "@/lib/drafts";
import { useDraftCorrectionsStore, withCorrections } from "@/stores/draft-corrections-store";
import type { DelegateRef } from "@/lib/delegations";
import type { AskedBefore } from "@/components/datasets/follows-on";
import { appsOfTurn } from "./chat-apps";
import { ChatAppCard } from "./tool-results/artifact";
import { writtenRoutines, RoutineResult } from "./tool-results/routine";
import { writtenWatches, WatchResult } from "./tool-results/watch";

import { TurnOperatorPlan } from "./operator-plan";
import { PlatformObjects } from "./tool-results/platform-objects";

import { TurnFiles } from "./turn-files";
import { TurnExtras } from "./turn-extras";
import { BubbleVoiceProvider, personBubble, type BubbleVoice } from "./chat-bubble";
import { StartingLine, useTurnElapsed } from "./work-fold";
import { MessageMeta, MessageSheet, MessageToolbar, useMessageActions } from "./message-actions";
import { selectedPassage, selectedPassageMessageId } from "./reply-quote";
import { SelectionReply } from "./selection-reply";
import { ReactionChips } from "./reaction-chips";
import { useToggleReaction } from "@/hooks/use-message-reactions";
import { useMessageTouch } from "@/hooks/use-message-touch";

import { withoutLeadingRule } from "@/lib/markdown-text";
import { MarkdownContent } from "./markdown-content";

interface MessageItemProps {
  delegations?: Delegation[];
  message: ChatMessage;
  /**
   * Open this turn's last tool step on mount.
   *
   * Set for the most recent turn that used a tool - see `lastToolTurnIndex`. The last
   * thing the agent did stays open when somebody comes back to the chat, and everything
   * before it is one line. Opening every finished call made a reopened conversation a
   * wall of results; opening none of them hid the thing that was asked for.
   */
  /** The published agent that answered. Absent for the general assistant. */
  /** The agent that produced this turn, when one did. */
  agent?: Agent;
  groupPosition?: "first" | "middle" | "last" | "single";
  /**
   * This message continues the turn above it rather than starting one.
   *
   * True for the later segments of a run that parked on an approval and was
   * resumed - see `continuesTurn` in `MessageList`. The avatar and the agent's
   * name are drawn once at the top of the turn; a segment that repeated them made
   * one run read as three agents answering the same question. The gutter is kept
   * empty rather than removed, so the whole turn stays in one column.
   */
  continuesTurn?: boolean;
  /** Adjacent posts sharing one room heading still have separate actions. */
  roomFollowUp?: boolean;
  roomFollowed?: boolean;
  /**
   * The turn ends here, so the time and the cost belong under this message.
   *
   * False for every segment of a grouped turn but the last. A run reports what it
   * has spent when it *parks*, so the footer drawn from the message that carries
   * the figure put the time, the tokens and the cost halfway up the answer, with
   * nothing under the end of it. Defaults to true: a message that is its own turn
   * ends it.
   */
  endsTurn?: boolean;
  /**
   * What the whole turn cost, when that was recorded on an earlier segment of it.
   *
   * Passed rather than read off the message for the reason above - `MessageList`
   * is the only thing that can see the turn. Absent falls back to this message's
   * own figure, which is the same thing for a turn of one message.
   */
  turnUsage?: TurnUsage;
  onRegenerate?: () => void;
  /**
   * The conversation's latest finished answer. On a desktop its actions show on
   * hover like every other turn's - a row of icons always in view under the
   * answer read as part of it. A phone has no hover, so there the latest
   * answer keeps them in view and earlier turns put them behind "More".
   */
  latest?: boolean;
  /** Fork the conversation at a message, given its id; absent where the reader may not (#2762). */
  onFork?: (messageId: string) => void;
  forkingMessageId?: string | null;
  /** In the test panel: a question can be pinned to ask again after each change (#2075). */
  pins?: PinnedPrompts;
  /** The agents the reader can see, which name the one a delegation asked. */
  agents?: readonly DelegateRef[];
  /** The question an answer replied to, when `MessageList` can see it. */
  question?: string;
  earlier?: boolean;
  /** Whose question an agent in a room answers. */
  askedBy?: string;
  /** What the person asked for, on the answer that ends the turn: a skill can be made of it. */
  request?: string;
}

/** Taller than this, an answer's actions wait at its end too: by the time its
 * reader gets there, the row at the top has scrolled out of view. */
const TALL_ANSWER_PX = 480;

function useTall(enabled: boolean): [(node: HTMLDivElement | null) => void, boolean] {
  const [node, setNode] = useState<HTMLDivElement | null>(null);
  const [tall, setTall] = useState(false);
  useEffect(() => {
    if (!enabled || node === null || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) =>
      setTall((entry?.contentRect.height ?? 0) > TALL_ANSWER_PX),
    );
    watch.observe(node);
    return () => watch.disconnect();
  }, [enabled, node]);
  return [setNode, enabled && tall];
}

export const MessageItem = memo(function MessageItem({
  message,
  delegations,
  agent,
  groupPosition,
  continuesTurn = false,
  roomFollowUp = false,
  roomFollowed = false,
  endsTurn = true,
  turnUsage,
  onRegenerate,
  latest = false,
  onFork,
  forkingMessageId = null,
  pins,
  agents = [],
  question,
  earlier = false,
  askedBy,
  request,
}: MessageItemProps) {
  // Passing a new object for every answer on each text delta defeated memo.
  const asked: AskedBefore | undefined = question === undefined ? undefined : { question, earlier };
  const t = useTranslations("chat");
  const locale = useLocale();
  const tInput = useTranslations("chat.input");
  const tActivity = useTranslations("pages.runs");
  const [sheetOpen, setSheetOpen] = useState(false);
  const mood = useAnswerMood(message);
  // Seen being made, so its cards may arrive; an answer opened later is simply there.
  const [fresh, setFresh] = useState(Boolean(message.isStreaming));
  if (message.isStreaming && !fresh) setFresh(true);
  const freshness = useMemo(() => ({ fresh, agent: agent ?? null }), [fresh, agent]);
  // Asked under the answer whether it helped: on the latest answer until it is
  // rated, and on any answer somebody chose "Rate this answer" for. Kept once
  // shown, so the rating's own dialogs are not unmounted by the rating.
  const [rating, setRating] = useState(false);
  const isUser = message.role === "user";
  // A room's reply is read in its thread, under the message it answers: no quote.
  const room = useRoomThreads();
  const inRoom = room !== null;
  // A mention sits in the text it was typed into; only one the text does not
  // carry - a turn sent before that was so - is shown as a chip beside it.
  const unplaced = (message.mentions ?? []).filter(
    (item) => stillMentioned(message.content, [item]).length === 0,
  );
  const updateMessage = useChatStore((state) => state.updateMessage);
  const openPreview = useFilePreviewStore((s) => s.open);
  const showPicture = useFilePreviewStore((s) => s.showPicture);
  const openSources = useSourcesPanelStore((s) => s.open);
  const toggleSources = useSourcesPanelStore((s) => s.toggle);
  const sourcesExpanded = useSourcesPanelStore((s) => s.isOpen && s.messageId === message.id);
  const corrections = useDraftCorrectionsStore((s) => s.texts);
  const { user: authUser } = useAuthStore();
  // A teammate's words in a project's chat: theirs, not the reader's "You".
  const teammate =
    isUser && message.sender && message.sender.user_id !== authUser?.id ? message.sender : null;
  // Someone in a channel whose account nobody here is known to own.
  const account = isUser ? namedAccount(message, authUser?.id) : null;
  // Somebody who has since left: never drawn as the reader.
  const former = isUser && message.senderGone === true;
  // In a room, the author has it open now - the dot the room's header shows too.
  const authorId = teammate
    ? teammate.user_id
    : isUser && !former && !account
      ? authUser?.id
      : undefined;
  const here = authorId !== undefined && room?.present?.has(authorId) === true;
  // Read once per turn and handed to each step, so a public surface can render the
  // same step without a session - see `TurnParts`.
  const mcpServers = useMcpToolServers(isUser ? null : (message.agentId ?? null));
  const isGrouped = groupPosition && groupPosition !== "single";
  // The Architect's window and the Builder's test panel: a narrow column beside
  // the page, where the full chat's spacing spent most of the width on air.
  const compact = useInChatScope();

  // The turn's cost, which a grouped turn recorded on the segment that parked
  // rather than on the one the footer is drawn under.
  const footerUsage = turnUsage ?? message.usage;
  // A stopped turn with work folds it into "Stopped after 12s", which says it; the
  // footer's own marker is for a turn cut off with nothing to fold.
  const stopFolded =
    message.wasStopped === true &&
    groupWorkParts(
      runsOf(
        message.parts?.length
          ? message.parts
          : buildAssistantParts(
              message.toolCalls ?? [],
              message.content,
              message.id,
              message.thinking,
            ),
      ),
    ).some((group) => group.kind === "work");
  // A turn produced something worth a footer if it wrote content *or* left a
  // timeline part - the latter is the ask-only turn that was stopped after
  // answering a question and before any text (#502), which otherwise loses its
  // stopped indicator, timestamp and cost.
  const hasBody =
    Boolean(message.content) ||
    (inRoom && isUser && Boolean(message.files?.length)) ||
    (!isUser && ((message.parts?.length ?? 0) > 0 || message.runFailed === true));
  const sources = !isUser ? extractSources(message, t) : [];
  const canShowActions = !message.isStreaming && hasBody && endsTurn;
  // Footer actions belong on the segment that ends the turn. A passage in an
  // earlier saved segment is still selectable, and Reply quotes that segment.
  const canQuotePassage = !message.isStreaming && hasBody;
  const hasSources = sources.length > 0 && !message.isStreaming;
  const ownSession = useOwnSession();
  const appCards = useMemo(
    () => (isUser ? [] : appsOfTurn(toolCallsOf(message), message)),
    [isUser, message],
  );
  const apps = useMemo(
    () => appCards.flatMap((app) => (app.published ? [app.published] : [])),
    [appCards],
  );
  const routines = !isUser && authUser ? writtenRoutines(toolCallsOf(message)) : [];
  const watches = !isUser && authUser ? writtenWatches(toolCallsOf(message)) : [];
  // What the Copy action takes: the answer and the drafts the turn wrote, as plain text.
  // A cancelled message's flat content can contain every previous
  // progress update. Preview, reply and copy the visible fragment.
  const answer =
    !isUser && (message.wasStopped || message.runFailed)
      ? (message.parts?.findLast((part) => part.type === "text")?.content ?? message.content)
      : message.content;
  const visibleText =
    !isUser && toolCallsOf(message).length > 0 ? withoutLeadingRule(answer) : answer;
  const copyText = withDraftText(
    visibleText,
    isUser
      ? []
      : withCorrections(draftsOf(toolCallsOf(message)), corrections, message.conversationId ?? ""),
  );
  const onCiteClick = hasSources
    ? (index: number) => openSources(sources, index, message.id)
    : undefined;

  // Whose words these are, which the bubbles of the turn's text are drawn in.
  // A room sets everybody's flat on the left, the reader's too (#3902).
  const flat = inRoom && !compact;
  // Somebody wrote to the reader by name: the whole message stands out, not only the name.
  const namesMe =
    flat &&
    message.sender?.user_id !== room?.myId &&
    !!message.mentions?.some((item) => isMe(item, room?.myId));
  const followUp = flat && roomFollowUp;
  const authorName = teammate
    ? teammate.name
    : former
      ? t("rail.formerMember")
      : isUser
        ? message.speaking
          ? t("voice.view.youNow")
          : (accountName(account, tActivity) ?? ((flat && authUser?.full_name) || t("rail.you")))
        : (agent?.name ?? t("rail.agent"));
  const voice: BubbleVoice = flat
    ? { kind: "room" }
    : teammate || former || account
      ? { kind: "person" }
      : isUser
        ? { kind: "self" }
        : { kind: "agent" };
  // Which side the person's message sits on: the right is the chat's, never a room's.
  const right = isUser && !flat;
  // Nobody has to be told which words are theirs: the side and the bubble say it.
  const plainOwn = right && !teammate && !former && !account && !message.speaking;
  const faceSize = compact ? "h-6 w-6" : right ? "h-7 w-7" : "h-9 w-9";
  const react = useToggleReaction(message);
  const rowRef = useRef<HTMLDivElement>(null);
  const { actions, dialogs, reply, copyInline, quotePassage } = useMessageActions({
    message: visibleText === message.content ? message : { ...message, content: visibleText },
    isUser,
    teammate,
    agent,
    copyText,
    onRegenerate,
    onFork,
    forkingMessageId,
    pins,
    request,
    asked,
    onRate: () => setRating(true),
    selectedPassage: () => selectedPassage(rowRef.current),
    selectedPassageMessageId: () => selectedPassageMessageId(rowRef.current),
  });
  const reachable = canShowActions && (react !== null || actions.length > 0);
  // The reader's own messages sit on the right and are pulled the other way.
  const own = right && !teammate && !former && !account;
  const touch = useMessageTouch({
    onLongPress: reachable ? () => setSheetOpen(true) : null,
  });
  const mine = new Set((message.reactions ?? []).filter((g) => g.mine).map((g) => g.emoji));
  const meta = (
    <MessageMeta timestamp={message.timestamp} usage={isUser ? undefined : footerUsage} />
  );
  const [measured, tall] = useTall(reachable && !isUser);
  const sentText = isUser ? message.content : null;
  useLayoutEffect(() => {
    const row = rowRef.current;
    const body = row?.querySelector<HTMLElement>(".chat-gesture-body");
    return sentText !== null && row && body ? landMessage(sentText, row, body) : undefined;
  }, [sentText]);
  const asking =
    canShowActions &&
    !isUser &&
    !message.isTemporaryId &&
    (rating || (latest && message.user_rating == null));

  // A room marks who is reading. Keep availability in the card so two
  // different states never share a dot on the same face.
  const teammateFace = teammate && (
    <PersonFace person={teammate} className={cn(faceSize, "text-[10px]")} />
  );
  const disc = (
    <div
      className={cn(
        "z-10 flex flex-shrink-0 items-center justify-center rounded-full",
        // A teammate's face clips itself, and their presence dot sits on its
        // edge, where clipping this box would cut it off.
        !teammate && "overflow-hidden",
        faceSize,
        // A fill only behind the fallback icon. A face or a picture brings its
        // own disc, and a dark one behind it showed as a thin ring wherever the
        // two edges did not quite meet.
        isUser && !authUser && "bg-foreground text-background",
        !isUser && !agent && "bg-muted text-foreground",
      )}
    >
      {teammate ? (
        inRoom ? (
          <PersonCardTrigger userId={teammate.user_id} name={teammate.name}>
            {teammateFace}
          </PersonCardTrigger>
        ) : (
          <Presence kind="person" userId={teammate.user_id} card={{ name: teammate.name }}>
            {teammateFace}
          </Presence>
        )
      ) : former || account ? (
        <span className="bg-muted text-muted-foreground grid h-full w-full place-items-center">
          <UserRound className="h-3.5 w-3.5" aria-hidden />
        </span>
      ) : isUser ? (
        <YouFace />
      ) : agent ? (
        <AgentAvatar
          agentId={agent.id}
          slug={agent.slug}
          hasAvatar={agent.has_avatar}
          colorSlot={agent.avatar_color}
          size="md"
          mood={mood}
          className="h-full w-full border-0"
        />
      ) : (
        <Bot className="h-4 w-4 sm:h-5 sm:w-5" />
      )}
    </div>
  );
  // Beside the disc rather than in it: the disc clips whatever it holds to a circle.
  const avatar = here ? (
    <div className="relative flex-shrink-0">
      {disc}
      <span
        data-here
        aria-hidden
        className="bg-online ring-background absolute right-0 bottom-0 z-10 size-2.5 rounded-full ring-2"
      />
    </div>
  ) : (
    disc
  );

  const name = (
    <span
      className={cn(
        "truncate",
        compact
          ? "text-muted-foreground text-xs font-medium"
          : flat
            ? "text-foreground text-base font-semibold"
            : "text-muted-foreground text-sm font-normal",
      )}
    >
      {authorName}
      {!isUser && message.agentVersion !== undefined && (
        <span className="text-muted-foreground font-normal"> · v{message.agentVersion}</span>
      )}
    </span>
  );

  const sheetButton = reachable && (
    <button
      type="button"
      className="text-muted-foreground active:bg-accent touch:inline-flex -my-2 hidden size-10 shrink-0 items-center justify-center rounded-full"
      data-short-answer-menu={(!isUser && latest && !tall) || undefined}
      aria-label={t("actions.title")}
      aria-haspopup="dialog"
      onClick={() => setSheetOpen(true)}
    >
      <MoreHorizontal aria-hidden className="size-4" />
    </button>
  );

  const words = (
    <MessageBody
      message={message}
      isUser={isUser}
      mcpServers={mcpServers}
      agents={agents}
      endsTurn={endsTurn}
      onCiteClick={onCiteClick}
    />
  );
  const row = (
    <div
      ref={rowRef}
      // The anchor the turn rail scrolls to. On the row rather than on a wrapper
      // of its own, so the rail lands on the top of the turn and not on a box
      // drawn around it.
      data-message-id={message.id}
      data-room-row={flat || undefined}
      data-room-follow-up={followUp || undefined}
      data-live-answer={(!isUser && message.isStreaming) || undefined}
      data-fresh={(!isUser && fresh) || undefined}
      data-own-message={own || undefined}
      data-names-me={namesMe || undefined}
      data-chat-message-key={message.clientMessageId ?? message.renderKey ?? message.id}
      className={cn(
        // The face and the name on one line over the message, as in the
        // Architect's window, and the message under them at the column's full
        // width: a column of avatars beside every turn spent a gutter on a face
        // that only needs saying once per turn.
        "group relative flex flex-col overflow-visible",
        flat ? "gap-0.5" : compact ? "gap-2" : "gap-2",
        // Each edge decided once, and never as `py-*` with a `pt-0` over it: two
        // utilities of equal specificity leave which one wins to the order of the
        // generated stylesheet, and a segment reading `py-3 pt-0 pb-0` kept its
        // padding. Longhand both ways, so the class list says what it does.
        //
        // Zero against a segment of the same turn, on both edges. The ordinary
        // gap between messages would read as a pause the run never took - and a
        // turn that ran three commands is three segments, each carrying one step,
        // so three steps of one run sat two message-gaps apart and looked like
        // three separate things the agent did.
        //
        // 12px a side between messages, not 16: under every message sits its row of
        // time and actions, 36px that is empty until hovered, so 32px on top of it
        // left a 68px hole between a question and its answer (#2302).
        continuesTurn ? "pt-0" : followUp ? "pt-0.5" : compact || isGrouped ? "pt-2" : "pt-3",
        !endsTurn
          ? "pb-0"
          : flat && roomFollowed
            ? "pb-0.5"
            : compact || isGrouped
              ? "pb-2"
              : "pb-3",
        // Its time and actions stand under it, in room kept for them.
        plainOwn && !continuesTurn && "pb-9",
        right && "items-end",
        // A room's row reaches the edges of its column, so it lights up whole under the pointer.
        flat &&
          "hover:bg-foreground/[0.03] -mx-[var(--chat-content-padding,0.625rem)] px-[var(--chat-content-padding,0.625rem)] transition-colors",
        namesMe &&
          "bg-(--names-me) shadow-[inset_3px_0_0_var(--color-warning)] [--names-me:color-mix(in_oklch,var(--color-warning)_18%,var(--color-background))] hover:bg-(--names-me)",
      )}
      {...touch.handlers}
    >
      {reachable && !(right && !continuesTurn) && (
        <MessageToolbar
          actions={actions}
          reply={reply}
          react={react}
          mine={mine}
          meta={meta}
          compact={compact}
          floating={flat}
          own={right}
        />
      )}
      {/* Which agent answered, on the turn it answered: a conversation that
          switched agents mid-way says so, instead of relabelling the whole thread
          with whatever is selected now. The version, where the transcript
          recorded one, because this turn was answered by one frozen spec. */}
      {followUp && (
        <div className="text-muted-foreground absolute top-0.5 left-[var(--chat-content-padding,0.625rem)] w-9 text-center text-xs leading-6 tabular-nums opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
          <span className="sr-only">{authorName} </span>
          <time dateTime={message.timestamp.toISOString()}>
            {/* The gutter has no room for "PM", which the message above already says. */}
            {new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" })
              .formatToParts(message.timestamp)
              .filter((part) => part.type !== "dayPeriod")
              .map((part) => part.value)
              .join("")
              .trim()}
          </time>
          {reachable && (
            <button
              type="button"
              className="touch:block absolute -inset-x-0.5 -inset-y-0.5 hidden rounded"
              aria-label={t("actions.title")}
              aria-haspopup="dialog"
              onClick={() => setSheetOpen(true)}
            />
          )}
        </div>
      )}
      {!continuesTurn && !followUp && plainOwn && (
        <div data-message-author className="absolute right-0 bottom-0 z-10 flex h-7 items-center">
          <span className="sr-only">{authorName}</span>
          {reachable && (
            <MessageToolbar
              actions={actions}
              reply={reply}
              react={react}
              mine={mine}
              meta={meta}
              compact={compact}
              own
              inline
            />
          )}
          {sheetButton}
        </div>
      )}
      {!continuesTurn && !followUp && !plainOwn && (
        <div
          data-message-author
          className={cn(
            "flex items-center gap-2",
            right && "flex-row-reverse",
            // A room's words sit right under the name, as a messenger sets them:
            // the face hangs beside both instead of making the name line its height.
            flat && "relative min-h-5 pl-11",
          )}
        >
          {flat ? (
            <div data-room-face className="absolute top-0 left-0">
              {avatar}
            </div>
          ) : (
            (isUser || !agent) && avatar
          )}
          {agent && !flat && !isUser ? (
            <AgentPanelButton agentId={agent.id}>
              {avatar}
              {name}
            </AgentPanelButton>
          ) : (
            name
          )}
          {account && (
            <Badge variant="outline" className="shrink-0">
              {tActivity("unverifiedSender")}
            </Badge>
          )}
          {flat && !isUser && (
            <span className="text-muted-foreground min-w-0 truncate text-xs">
              {askedBy ? t("room.answers", { name: askedBy }) : t("room.agent")}
            </span>
          )}
          {flat && (
            <time
              dateTime={message.timestamp.toISOString()}
              className="text-muted-foreground text-xs tabular-nums"
            >
              {message.timestamp.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}
            </time>
          )}
          {sheetButton}
          {reachable && right && (
            <MessageToolbar
              actions={actions}
              reply={reply}
              react={react}
              mine={mine}
              meta={meta}
              compact={compact}
              own={isUser}
              inline
            />
          )}
        </div>
      )}
      <BubbleVoiceProvider value={voice}>
        <div
          ref={measured}
          style={
            flat && !isUser
              ? ({ "--agent-voice": seedPastel(message.agentId ?? message.id) } as CSSProperties)
              : undefined
          }
          className={cn(
            // Room for the round ground of the first action, which hangs past the text.
            "space-y-2 overflow-clip [overflow-clip-margin:8px]",
            right ? "flex max-w-[85%] flex-col items-end" : "w-full",
            // Under the name, beside the face, as a room's messages are read.
            flat && "max-w-5xl pl-11",
            // An agent speaks up along a thin edge in its own colour.
            flat && !isUser && "room-agent-voice",
            !isUser && !compact && "chat-agent-reply",
            "chat-gesture-body",
          )}
        >
          {isUser && unplaced.length > 0 && (
            <div className={cn("flex flex-wrap gap-2", right && "justify-end")}>
              {unplaced.map((item) => (
                <MentionChip key={`${item.kind}:${item.id}`} item={item} />
              ))}
            </div>
          )}
          {isUser &&
            (() => {
              const attachments: AttachmentDisplay[] =
                message.files && message.files.length > 0
                  ? message.files.map((f) => ({ kind: kindFor(f), file: f }))
                  : (message.fileIds ?? []).map((id) => ({ kind: "unknown" as const, id }));
              if (attachments.length === 0) return null;
              // `items-start`, or a flex row stretches every child to the tallest
              // one: a PDF card beside a photograph rendered at 256 px became a
              // 256 px card with its content at the top and a field of empty border
              // under it.
              return (
                // `justify-end`: a person's files sit flush right with their
                // message, also on the second row a wrap starts.
                <div className={cn("flex flex-wrap items-start gap-2", right && "justify-end")}>
                  {attachments.map((att) =>
                    att.kind === "image" ? (
                      <button
                        type="button"
                        key={att.file.id}
                        onClick={() => showPicture(att.file)}
                        // Drawn inside its edge: the message clips what reaches past it.
                        className="hover:outline-foreground/40 focus-visible:outline-ring block cursor-zoom-in overflow-hidden rounded-xl border outline-2 -outline-offset-2 outline-transparent transition-[outline-color]"
                        title={t("openFile", { name: att.file.filename })}
                      >
                        <KeptImage
                          fileId={att.file.id}
                          alt={att.file.filename}
                          width={320}
                          height={256}
                          className="h-auto max-h-64 w-auto max-w-xs object-contain"
                        />
                      </button>
                    ) : "file" in att ? (
                      // The chip the composer showed before it was sent: a name, a
                      // type, and a click that opens it. The tile with a preview band
                      // stacked eight pastes into a wall of empty pages above the
                      // question they came with.
                      <FileCard
                        key={att.file.id}
                        name={att.file.filename}
                        mimeType={att.file.mime_type}
                        typeLabel={
                          PASTED.test(att.file.filename) ? tInput("pastedLabel") : undefined
                        }
                        compact
                        onOpen={() => openPreview(att.file)}
                      />
                    ) : (
                      /* A legacy attachment, stored without the metadata the panel needs
                       to render it, so the only thing to offer is the file itself. */
                      <FileChip
                        key={att.id}
                        filename={t("attachedFile")}
                        href={getFileUrl(att.id)}
                      />
                    ),
                  )}
                </div>
              );
            })()}

          {message.replyTo && !isUser && !inRoom && (
            <ReplyQuote reply={message.replyTo} agents={agents} align={isUser ? "end" : "start"} />
          )}
          <AnswerContext
            value={
              isUser
                ? null
                : {
                    messageId: message.id,
                    choiceScope:
                      message.conversationId && !message.isLocalContinuation
                        ? {
                            conversationId: message.conversationId,
                            renderId: message.renderKey ?? message.id,
                            savedId:
                              message.persistedId ??
                              (message.isTemporaryId ? undefined : message.id),
                          }
                        : undefined,
                    sources,
                    cite: onCiteClick,
                    publishedApps: apps.length ? apps : undefined,
                  }
            }
          >
            {room?.roomId ? (
              <MessageWords
                roomId={room.roomId}
                messageId={message.persistedId ?? message.id}
                content={message.content}
              >
                {words}
              </MessageWords>
            ) : (
              words
            )}
          </AnswerContext>
          {room?.roomId && !message.isStreaming && (
            <RoomLinks roomId={room.roomId} text={message.content} />
          )}
          {room?.roomId && !message.isStreaming && !message.isTemporaryId && (
            <MessageKeeps
              roomId={room.roomId}
              messageId={message.persistedId ?? message.id}
              content={message.content}
              readOnly={room.keep === undefined}
            />
          )}

          {message.reactions !== undefined && (
            // Under the message, with air above them, as Slack has them. Kept mounted
            // while empty, so the first one put on it is seen landing.
            <ReactionChips
              groups={message.reactions ?? []}
              onToggle={react}
              end={right}
              className="pt-1 pb-0.5"
            />
          )}

          {!isUser && endsTurn && message.runWaitingReason === ASK_ALL_OWNER_LOST_CONFIGURATION && (
            <p role="status" className="text-muted-foreground max-w-2xl text-sm">
              {t("controls.askAllStillWaiting")}
            </p>
          )}

          {!isUser && message.runFailed && endsTurn && (
            <RunFailedNotice
              error={message.runError}
              answered
              runId={message.runId}
              onRetry={onRegenerate}
            />
          )}

          {!isUser && (
            <TurnOperatorPlan calls={toolCallsOf(message)} live={Boolean(message.isStreaming)} />
          )}
          {!isUser && <PlatformObjects calls={toolCallsOf(message)} />}

          {!isUser && routines.length > 0 && (
            <div className="mt-1 max-w-xl space-y-2">
              {routines.map((routine) => (
                <RoutineResult key={routine.id} routine={routine} />
              ))}
            </div>
          )}

          {!isUser && watches.length > 0 && (
            <div className="mt-1 max-w-xl space-y-2">
              {watches.map((watchId) => (
                <WatchResult key={watchId} watchId={watchId} />
              ))}
            </div>
          )}

          {!isUser && appCards.length > 0 && (
            // What the turn made, under what it said: the app is the answer to
            // "build me a dashboard", and it used to be one line inside the folded
            // work above the reply.
            <div className="mt-1 w-full space-y-2">
              {appCards.map((app, index) => (
                <ChatAppCard
                  live={ownSession && index === appCards.length - 1}
                  key={app.id}
                  app={app}
                  returnTo={
                    message.conversationId ? `/chat?id=${message.conversationId}` : undefined
                  }
                />
              ))}
            </div>
          )}

          {!isUser && !message.isStreaming && (
            <TurnDelegations
              toolCalls={toolCallsOf(message)}
              delegations={delegations}
              parent={agent}
              agents={agents}
            />
          )}

          {!isUser && !message.isStreaming && (
            <AnswerResults
              calls={toolCallsOf(message)}
              sources={sources}
              answer={message.content}
            />
          )}
          {hasSources && !isUser && (
            <div className="mt-1">
              <MessageSources
                sources={sources}
                expanded={sourcesExpanded}
                onToggle={() => toggleSources(message.id, sources)}
              />
            </div>
          )}

          {/* Under what the turn said and above its time and actions: a card the
            answer introduces belongs with the answer, not after its receipt. */}
          <TurnFiles message={message} />
          <TurnExtras message={message} agentName={agent?.name} />
          {/* In a room, what the run waits on and who answered it: part of the
            answer, so above the actions and the question whether it helped. */}
          {!isUser && endsTurn && message.runId !== undefined && room?.approval?.(message.runId)}

          {canShowActions &&
            ((!isUser && message.wasStopped === true && !stopFolded) ||
              message.turnId !== undefined ||
              message.interrupted) && (
              <div className="text-muted-foreground flex flex-wrap items-center gap-2">
                {!isUser && message.wasStopped === true && !stopFolded && (
                  /* A stopped run leaves whatever had been written when the socket
                 closed, and that reads exactly like a finished answer - so a
                 reader takes a truncated one as everything the agent had to say.
                 First in the row, where it is read before the time and the cost;
                 a turn whose work folded says it in that line instead. */
                  <span className="text-muted-foreground flex items-center gap-1 text-xs">
                    <OctagonPause className="h-3 w-3" aria-hidden />
                    {t("turnWasStopped")}
                  </span>
                )}
                {/* A turn spoken in a call (#54), and one the caller talked over -
                whose text is cut to roughly what was heard. */}
                {message.turnId !== undefined && (
                  <span className="text-muted-foreground flex items-center gap-1 text-xs">
                    <Mic className="h-3 w-3" aria-hidden />
                    {t("voice.view.voice")}
                  </span>
                )}
                {message.interrupted && (
                  <span
                    title={t("voice.view.interruptedTitle")}
                    className="text-foreground flex items-center gap-1 text-xs font-medium"
                  >
                    <Pause className="text-warning h-3 w-3" aria-hidden />
                    {t("voice.view.interrupted")}
                  </span>
                )}
              </div>
            )}

          {canShowActions && !isUser && footerUsage?.partial_reason && (
            /* Not behind the hover: an answer that is only part of what was asked
             says so where it is read, not where the pointer happens to rest. */
            <PartialBadge reason={footerUsage.partial_reason} />
          )}

          {/* Right under the answer, before it asks whether it helped. */}
          {(tall || (reachable && !isUser && latest)) && (
            <div className={cn(!tall && "md:hidden")} data-answer-end={latest || undefined}>
              <MessageToolbar
                actions={actions}
                reply={reply}
                react={react}
                mine={mine}
                meta={meta}
                copyInline={copyInline}
                end
              />
            </div>
          )}

          {asking && (
            <div
              className={cn(
                "text-muted-foreground flex items-center gap-2 text-xs",
                // Asked by the pointer, unless the person asked to rate it from ⋯.
                // Unseen rather than gone, so Tab still reaches the thumbs; a
                // phone rates from the message's menu instead.
                !rating &&
                  "touch:hidden opacity-0 transition-opacity group-hover:opacity-100 has-[:focus-visible]:opacity-100 motion-reduce:transition-none",
              )}
            >
              {t("actions.wasHelpful")}
              <RatingButtons
                messageId={message.id}
                conversationId={message.conversationId ?? ""}
                currentRating={message.user_rating ?? null}
                ratingCount={message.rating_count ?? undefined}
                isAssistant
                asked={asked}
                onRatingChange={(updatedData) => {
                  setRating(true);
                  updateMessage(message.id, (msg) => ({
                    ...msg,
                    user_rating: updatedData.rating,
                    rating_count: updatedData.rating_count,
                  }));
                }}
              />
            </div>
          )}
        </div>
      </BubbleVoiceProvider>
      {dialogs}
      {reachable && (
        <MessageSheet
          open={sheetOpen}
          onOpenChange={setSheetOpen}
          preview={
            <div
              inert
              className={cn(
                "line-clamp-5 rounded-2xl px-3.5 py-2 text-sm [overflow-wrap:anywhere]",
                isUser
                  ? cn(personBubble(voice), "whitespace-pre-wrap")
                  : "bg-card text-foreground prose-sm",
              )}
            >
              {isUser ? (
                visibleText
              ) : (
                <MarkdownContent
                  inertImages
                  bareCode
                  content={withoutLeadingRule(visibleText).slice(0, 1000)}
                />
              )}
            </div>
          }
          actions={actions}
          reply={reply}
          react={react}
          mine={mine}
          meta={meta}
          end={own}
        />
      )}
      {quotePassage && (
        <SelectionReply host={rowRef} enabled={canQuotePassage} onReply={quotePassage} />
      )}
    </div>
  );
  // A teammate the reader blocked: folded away until the reader asks to see it.
  const shown = <FreshAnswer value={freshness}>{row}</FreshAnswer>;
  return teammate ? <BlockedFold authorId={teammate.user_id}>{shown}</BlockedFold> : shown;
});

/**
 * One turn's content: the "Thinking…" placeholder, then either the ordered
 * part timeline or the legacy thinking / text / tool-call fallback.
 *
 * Extracted from `MessageItem` because it was a ~75-line render IIFE inside an
 * already long component - the same body the hosted page renders through
 * `TurnParts`, which is the reason it is a component rather than a branch.
 */
function MessageBody({
  message,
  isUser,
  mcpServers,
  agents,
  endsTurn,
  onCiteClick,
}: {
  message: ChatMessage;
  isUser: boolean;
  mcpServers: ReturnType<typeof useMcpToolServers>;
  agents: readonly DelegateRef[];
  /** The run's span is said once, under the turn's last segment. */
  endsTurn: boolean;
  onCiteClick?: (index: number) => void;
}) {
  // In a room the thread root is already visible, but a selected passage of it is a quote.
  const inRoom = useRoomThreads() !== null;
  const reply = message.replyTo;
  const quote = isUser && reply ? (inRoom && !reply.passage ? reply.quoted : reply) : undefined;
  const workingSince = useWorkingStore((state) =>
    message.isStreaming && message.conversationId ? state.since[message.conversationId] : undefined,
  );
  const startedAt =
    (workingSince ? new Date(workingSince) : message.runStartedAt) ?? message.timestamp;
  const parts = message.parts?.length
    ? message.parts
    : !isUser
      ? buildAssistantParts(message.toolCalls ?? [], message.content, message.id, message.thinking)
      : [];
  const useParts = !isUser && parts.length > 0;
  const setupPart = parts.find((part) => part.type === "model_setup");

  // The turn's live line, until its first step, thought or word streams in.
  const showPlaceholder =
    !isUser && !!message.isStreaming && !message.content && parts.length === 0;
  const elapsed = useTurnElapsed(startedAt, showPlaceholder);

  return (
    <>
      {/* The stretch between asking and the first token, which is the one moment
          in a turn with nothing else on screen to look at. A capsule rather than
          a mark beside loose text: it is one object saying one thing, and it
          holds its shape while the word inside it changes. */}
      {showPlaceholder && <StartingLine elapsedMs={elapsed} />}

      {!isUser && message.animateSetupReply && setupPart ? (
        <ModelSetupReply
          text={message.content}
          agentId={setupPart.setupAgentId}
          messageId={message.persistedId ?? message.id}
        />
      ) : useParts ? (
        /* Ordered timeline: each part in arrival order, with runs of tool
           calls on one rail. The same component the hosted page renders. */
        <TurnParts
          messageId={message.persistedId ?? message.id}
          messageSaved={
            !message.isLocalContinuation && (!message.isTemporaryId || !!message.persistedId)
          }
          allowSetupActions
          parts={parts}
          fileSource={message.fileSource}
          isStreaming={Boolean(message.isStreaming)}
          isUser={isUser}
          mcpServers={mcpServers}
          agents={agents}
          onCiteClick={onCiteClick}
          startedAt={startedAt}
          durationMs={endsTurn ? message.runDurationMs : undefined}
          stopped={message.wasStopped === true}
          failed={message.runFailed === true}
          waitingFor={message.runWaitingFor}
        />
      ) : (
        /* Legacy fallback: user / pre-parts messages. */
        <>
          {(message.content || quote || message.speaking) && (
            <TextBubble
              text={message.content}
              unsettled={message.speaking?.unsettled}
              replyTo={quote}
              replyAgents={agents}
              showCursor={!isUser && Boolean(message.isStreaming)}
              isUser={isUser}
              onCiteClick={onCiteClick}
              mentions={isUser ? message.mentions : undefined}
              sourceMessageId={message.id}
            />
          )}
        </>
      )}
    </>
  );
}

/** The name the composer gives a long paste it turned into a file. */
const PASTED = /^pasted-\d{4}-\d{2}-\d{2}\.txt$/;

type AttachmentDisplay =
  | { kind: "image"; file: ChatMessageFile }
  | { kind: "file"; file: ChatMessageFile }
  | { kind: "unknown"; id: string };

function kindFor(file: ChatMessageFile): "image" | "file" {
  // A thumbnail only for a type the browser can draw inline. A TIFF has
  // `file_type: "image"` and `mime_type: "image/tiff"` but neither draws inline, so
  // it takes a file card, not a broken thumbnail whose src is the download URL
  // (#1591).
  if (isRenderSafeImage(file.mime_type)) return "image";
  return "file";
}

/**
 * A legacy attachment: a link, because that is all there is to offer.
 *
 * These rows were stored without the metadata a card or a viewer needs - no name, no
 * type, no size - so the file itself is the only thing that can be shown. Everything
 * written since renders as `FileCard`, which is why the clickable half of this is
 * gone: it opened the preview panel, and the panel needs exactly the metadata these
 * do not have.
 */
function FileChip({ filename, href }: { filename: string; href: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={filename}
      className="border-foreground/15 bg-card hover:border-foreground/40 inline-flex max-w-xs items-center gap-2 rounded-xl border px-3 py-2 text-left transition-colors"
    >
      <span className="bg-foreground/8 text-foreground/65 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg">
        <FileIcon name={filename} className="size-4" />
      </span>
      <span className="text-foreground min-w-0 flex-1 truncate text-sm font-medium">
        {filename}
      </span>
      <Paperclip className="text-muted-foreground h-3.5 w-3.5 shrink-0" />
    </a>
  );
}
