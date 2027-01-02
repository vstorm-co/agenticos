"use client";

import type { McpAppData } from "@/lib/mcp-apps-api";
import { clearApprovalNotice } from "@/lib/approval-cache";

import {
  activityPanel,
  workspaceActivityScope,
  type WorkspaceActivity,
} from "@/lib/workspace-activity";
import type { EnvironmentExecutionTarget } from "@/lib/conversation-environments-api";

import { toolLookupName } from "@/lib/tool-identity";

import type { Mentionable } from "@/types/mention";
import { ASK_ALL_NEEDS_CONFIGURATION, useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { currentChatControlScope, useChatControlsStore } from "@/stores/chat-controls-store";
import type { ApprovalMode } from "@/components/chat/chat-controls";

import { useMoney } from "@/components/providers/currency-provider";
import { useDesktopLiveTurn } from "./use-desktop-live-turn";
import { useDesktopRunControl } from "./use-desktop-run-control";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { qk } from "@/lib/query-keys";
import { refreshStartAfterTurn } from "@/lib/onboarding-api";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { useWebSocket } from "./use-websocket";
import { usePermissions } from "./use-permissions";
import { adoptAccountContext, contextSavedBy } from "@/lib/account-context";
import { appearanceChosenBy } from "@/lib/account-appearance";
import { adoptAccountLocale, localeChosenBy } from "@/lib/account-locale";
import { ApiError, getErrorMessage, parseErrorMessage } from "@/lib/api-error";
import { turnFileSourceFromEvent } from "@/lib/turn-file-source";
import { clientId } from "@/lib/ids";
import { keepOutbox, keptOutbox } from "@/lib/offline/device-cache";
import { nextStepEvent, withNextSteps, type NextStepEvent } from "@/lib/next-step-events";
import { coalesceChatFrames } from "@/lib/chat-frame-batch";
import { useChatStore, useAuthStore, useInChatScope, useOrgStore } from "@/stores";
import { useTenantId, useOrganizationList } from "@/hooks/use-organizations";
import { useAgentSelectionStore } from "@/stores";
import { addVisualImages, appendVisualArgs, dropVisualArgs } from "@/stores/visual-stream-store";
import { messageMark, type MessageMark } from "@/stores/chat-store";
import { isVisualTool } from "@/lib/visuals";
import { Perm } from "@/types/permissions";
import type {
  ActionRequest,
  AskUserAnswer,
  AskUserQuestion,
  BrowserFrame,
  ChatMessage,
  ChatMessageFile,
  ChatPerson,
  Compaction,
  ComputerAccessRequest,
  ConnectionRequest,
  PersonalServiceGap,
  UnavailableSkill,
  ConversationCost,
  ConversationMessagesResponse,
  Decision,
  Delegation,
  MessageReply,
  PendingApproval,
  QueuedMessage,
  ReviewConfig,
  RoomDecision,
  RoomThread,
  SubagentFrame,
  ToolCall,
  ToolUIVisibilityStamp,
  TurnUsage,
  TurnFileSource,
  WSEvent,
} from "@/types";
import type {
  ParkedCall,
  ParkedQuestion,
  ResumedRun,
  RunAnswerResult,
  ToolApproval,
  WireQuestion,
} from "@/types/runs";
import { questionAnswerResult, retainQuestionAnswerResult } from "@/lib/question-answers";
import { toAskUserQuestions } from "@/lib/ask-user-questions";
import {
  applyDelegationFrame,
  closeOpenDelegations,
  resolveAwaitingOnResume,
  resumeFailureStatus,
} from "@/lib/delegations";
import { retainedChatBrowses, applyBrowserFrame, type Browse } from "@/lib/browse";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";
import { settleText } from "@/lib/turn-timeline";
import {
  buildAssistantParts,
  conversationMessageToChatMessage,
  replyFromWire,
  type RawMessage,
  type WireReply,
} from "@/lib/conversation-to-chat";
import { forgetRoomQuotes, removeFromRoom } from "@/lib/room-removal";
import { withReader } from "@/hooks/use-room-activity";
import type { UnreachedPerson } from "@/types/chat";
import type { RoomActivity, RoomReader } from "@/types/room-activity";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { setUrlParam } from "@/lib/utils";
import { projectFolderKey, useProjectFoldersStore } from "@/stores/project-folders-store";
import { isDesktopShell, readShellInfo } from "@/lib/desktop/shell";
import { useWorkOnStore } from "@/stores/work-on-store";
import { useConversationStore, useWorkingStore } from "@/stores";
/** A correction sent to the running turn, shown until it reaches the model. */
export interface SteerDraft {
  id: string;
  text: string;
}

export type { QueuedMessage } from "@/types/chat";

/** One conversation, including the one a first question has not named yet. */
/**
 * Frames that come only once a new conversation's run is stored: the model is
 * being called, a turn was saved, the run parked or ended.
 */
const LISTABLE_AFTER: ReadonlySet<string> = new Set([
  "model_request_start",
  "model_setup_required",
  "message_saved",
  "tool_approval_required",
  "user_question_required",
  "error",
  "complete",
]);

interface ConversationRef {
  id: string | null;
}

interface UseChatOptions {
  conversationId?: string | null;
  /** The selected agent hides calls this person may not see; see `locksAskAll`. */
  askAllLocked?: boolean;
  requestedQuestionRunId?: string | null;
  onConversationCreated?: (conversationId: string) => void;
  /**
   * A conversation this socket started can be listed: its run is stored, so a
   * listing read now names the agent it is with. `conversation_created` comes
   * before the run, and a list read then drew the row with no agent.
   */
  onConversationListable?: (conversationId: string) => void;
  /**
   * An assistant turn reached the database.
   *
   * Which agent a conversation was with is the server's answer, derived from
   * the turns stored in it - so this is the first moment a listing fetched
   * before the answer can be told who gave it.
   */
  onTurnSaved?: () => void;
  /**
   * The socket came back after dropping mid-answer.
   *
   * Every frame that ends a turn arrives on the socket, so a socket that went
   * away ends nothing: without this the composer spun for ever and the only way
   * out was a page reload. The turn itself is still being written server-side,
   * so what this asks for is a re-read of the transcript - the place a finished
   * turn actually lands.
   */
  onTurnInterrupted?: () => void;
  /**
   * The Builder's test panel (#2074): every turn is a test run, of the draft or
   * of one environment's version. Absent everywhere else.
   */
  testing?: ChatTesting;
  workspaceTarget?: EnvironmentExecutionTarget;
  /**
   * The console page behind the chat, such as `/tables/{id}`, sent with each turn
   * so "this table" means the open one (#3904). Only the path: the server tells
   * the model it is context, and the page's content never leaves the browser.
   */
  page?: string | null;
  /**
   * The open conversation is a room (#3902): a message is a person's words for
   * its members, sent as a `room_message` frame and answered by nobody, so it
   * starts no turn and waits for none.
   */
  inRoom?: boolean;
  /** Wait for the restored conversation’s kind and write access before sending queued posts. */
  outboxReady?: boolean;
  /** A direct link can restore the transcript before it identifies a room. */
  conversationKnown?: boolean;
  /** A teammate's message landed in the open room: it is being read as it arrives. */
  onRoomMessageHeard?: (conversationId: string) => void;
  /**
   * A sent message named people who cannot open the chat. True when the caller
   * offers what to do about it; otherwise the author is only told.
   */
  onMentionsUnreached?: (conversationId: string, people: UnreachedPerson[]) => boolean;
}

/**
 * In a room, a message naming an agent with `@` is a question to it, asked as a
 * turn; anything else is a person's words for the room's members (#3902).
 */
function namedAgent(mentions: Mentionable[] | undefined): string | undefined {
  return mentions?.find((mention) => mention.kind === "participant")?.id;
}

/** Who a room's message asks: the agent it names, or the one whose thread it is in. */
export function askedAgent(
  mentions: Mentionable[] | undefined,
  thread: RoomThread | undefined,
): string | undefined {
  return namedAgent(mentions) ?? thread?.agentId;
}

/** The message a reply names to the server, which finds the thread it is in. */
const answeredId = (reply: MessageReply): string => (reply.quoted ?? reply).messageId;

const quotedExcerpt = (reply: MessageReply | null): string | undefined => {
  const answered = reply?.quoted ?? reply;
  return answered?.passage ? answered.excerpt : undefined;
};

/** An answer's place under the question `messageId` asked in a room. */
const questionReply = (messageId: string): MessageReply => ({
  messageId,
  role: "user",
  excerpt: "",
});

function deliveryHeld(message: QueuedMessage): boolean {
  return message.roomUnconfirmed === true || message.refused !== undefined;
}

function humanRoomPost(message: QueuedMessage): boolean {
  return !message.retryOf && askedAgent(message.mentions, message.thread) === undefined;
}

/** What the test panel runs: the unpublished draft, or an environment (null is the default). */
export interface ChatTesting {
  draft: boolean;
  environmentId: string | null;
}

/** `threads` without `id`, or the same set when it was not there. */
function withoutThread(threads: ReadonlySet<string>, id: string | null): ReadonlySet<string> {
  if (id === null || !threads.has(id)) return threads;
  const next = new Set(threads);
  next.delete(id);
  return next;
}

/** Finished answers the transcript holds - saved ones, not a local bubble still to be renamed. */
function savedAnswers(messages: readonly ChatMessage[]): number {
  return messages.filter(
    (message) => message.role === "assistant" && !message.isStreaming && !message.isTemporaryId,
  ).length;
}

/** How often a person still writing says so, and how long a room shows it after. */
const TYPING_EVERY_MS = 3000;
const TYPING_SHOWN_MS = 6000;

/** What a running turn streams - drawn only into a turn this tab writes or follows. */
const TURN_FRAMES: ReadonlySet<string> = new Set([
  "model_setup_required",
  "model_request_start",
  "part_start",
  "tool_call_delta",
  "response_replaced",
  "visual_images",
  "text_delta",
  "thinking_delta",
  "tool_call",
  "tool_result",
  "user_question_required",
  "final_result",
  "subagent_start",
  "subagent_text_delta",
  "subagent_thinking_delta",
  "subagent_tool_call",
  "subagent_tool_result",
  "subagent_awaiting_approval",
  "subagent_complete",
  "browser_opened",
  "browser_step",
  "browser_frame",
  "browser_finished",
  "complete",
]);

interface TypingPerson {
  threadId?: string;
  conversationId: string;
  person: ChatPerson;
  until: number;
}

/** A room message this tab sent and the room has not yet handed back. */
interface RoomPost {
  message: QueuedMessage;
  /** The room it was written in. */
  conversationId: string | null;
  /** When it left, in epoch milliseconds: how far back a lookup has to read. */
  sentAt: number;
  /** Sent over a connection that dropped before its echo came. */
  stranded: boolean;
}

/** One page of a room's transcript, as the console reads it. */
const ROOM_PAGE = 100;
/** How many pages a lookup reads before it stops guessing. */
const ROOM_LOOKUP_PAGES = 20;
/** Slack for the browser's clock running ahead of the server's. */
const CLOCK_SLACK_MS = 5 * 60_000;

/**
 * Which of these client ids a room saved, as the id each was saved under.
 * Reads back page by page until the page reaches messages older than the
 * oldest was sent, so a busy room does not bury one; `null` when it never got
 * that far, which proves nothing either way.
 */
async function savedRoomPosts(
  conversationId: string,
  clientIds: readonly string[],
  sentAt: number,
): Promise<Map<string, string> | null> {
  const author = useAuthStore.getState().user?.id;
  const wanted = new Set(clientIds);
  const saved = new Map<string, string>();
  let before: string | undefined;
  for (let page = 0; page < ROOM_LOOKUP_PAGES; page += 1) {
    const params = new URLSearchParams({ latest: "true", limit: String(ROOM_PAGE + 1) });
    if (before) params.set("before", before);
    const response = await apiClient.get<ConversationMessagesResponse>(
      `/conversations/${encodeURIComponent(conversationId)}/messages?${params}`,
    );
    const items = response.items.slice(-ROOM_PAGE);
    for (const item of items) {
      if (
        item.sender?.user_id === author &&
        item.client_message_id &&
        wanted.has(item.client_message_id)
      )
        saved.set(item.client_message_id, item.id);
    }
    const oldest = items[0];
    if (
      response.items.length <= ROOM_PAGE ||
      oldest === undefined ||
      saved.size === wanted.size ||
      Date.parse(oldest.created_at) < sentAt - CLOCK_SLACK_MS
    )
      return saved;
    before = oldest.id;
  }
  return null;
}

/** The socket ended before this submission's acceptance was acknowledged. */
class RunAnswerInterrupted extends Error {}

/** Marks a parked batch the reader was found unable to answer. */
const notTheirs = (batch: string) => `not-theirs:${batch}`;

export function useChat(options: UseChatOptions = {}) {
  const tErrors = useTranslations("errors");

  const {
    conversationId,
    askAllLocked = false,
    requestedQuestionRunId,
    onConversationCreated,
    onConversationListable,
    onTurnSaved,
    onTurnInterrupted,
    testing,
    workspaceTarget = "agent",
    page = null,
    inRoom = false,
    outboxReady = true,
    conversationKnown = true,
    onRoomMessageHeard,
    onMentionsUnreached,
  } = options;
  const onRoomMessageHeardRef = useRef(onRoomMessageHeard);
  useEffect(() => {
    onRoomMessageHeardRef.current = onRoomMessageHeard;
  }, [onRoomMessageHeard]);
  const onMentionsUnreachedRef = useRef(onMentionsUnreached);
  useEffect(() => {
    onMentionsUnreachedRef.current = onMentionsUnreached;
  }, [onMentionsUnreached]);
  // Read at send time, so a message goes the way of the conversation it is sent in.
  const inRoomRef = useRef(inRoom);
  useEffect(() => {
    inRoomRef.current = inRoom;
  }, [inRoom]);
  // Room messages sent from this tab and not yet saved, by their client id: a
  // refusal puts the message back in the queue, saying why. Each keeps the room
  // it was written in, which is not always the room open when its answer comes.
  const roomPendingRef = useRef(new Map<string, RoomPost>());
  const roomRefusals = useRef(new Map<string, QueuedMessage[]>());
  const roomLookups = useRef(new Set<RoomPost>());
  // Read at send time, like the model and the approval mode below.
  const testingRef = useRef<ChatTesting | undefined>(testing);
  useEffect(() => {
    testingRef.current = testing;
  }, [testing]);
  // Read at send time: the page the person is on when they press Send.
  const pageRef = useRef<string | null>(page);
  useEffect(() => {
    pageRef.current = page;
  }, [page]);
  // `chat.unknownError` was in the catalog and read by nothing, while this hook
  // wrote the words out (#425). The `❌ Error:` in front of it is still English:
  // no catalog message holds it, so it belongs to the copy the guard has never
  // looked at rather than to this defect.
  const t = useTranslations("chat");
  const locale = useLocale();
  const money = useMoney();
  // The scope's own stores, for reads made in a callback rather than a render.
  const chatApi = useChatStore.useApi();
  const conversationApi = useConversationStore.useApi();
  const selectionApi = useAgentSelectionStore.useApi();
  const scoped = useInChatScope();
  const {
    adoptCreatedConversation,
    setCurrentConversationId,
    setCurrentCost,
    currentConversationId: currentConversationIdFromStore,
    isLoading: loadingTranscript,
    error: transcriptError,
  } = useConversationStore();
  const {
    messages,
    addMessage,
    updateMessage,
    appendTextDelta,
    appendThinkingDelta,
    addToolCallPart,
    updateToolCallPart,
    rewindMessage,
    clearMessages,
  } = useChatStore();

  const [isProcessing, setIsProcessing] = useState(false);
  // What the last turn cost, and *which conversation it was*. Replaced rather than
  // accumulated: the strip says "that turn", and a running total would be a second,
  // disagreeing answer to a question the billing pages already own.
  //
  // Keyed on the conversation because it is read after switching to another one. The
  // bare value survived the switch and the strip reported the previous thread's cost
  // under this one's input - a stale number that looked exactly like a real one.
  // Keyed, it simply is not returned, so the staleness is impossible rather than
  // cleaned up afterwards.
  const [liveUsage, setLiveUsage] = useState<{
    conversationId: string | null;
    usage: TurnUsage;
  } | null>(null);
  // Held in a ref instead of state because the WS handler reads it
  // synchronously: events arriving in the same tick (e.g. model_request_start
  // + text_delta in one server flush) need to see the just-created message id
  // without waiting for React's batched re-render. The handler never causes a
  // re-render based on this id, so state isn't needed.
  const currentMessageIdRef = useRef<string | null>(null);
  const attachedRef = useRef<string | null>(null);
  // A partial reply may be saved after cancellation. Keep its target until
  // session_ready ends cleanup.
  const stoppedMessageIdRef = useRef<string | null>(null);
  const stopConfirmedRef = useRef(false);
  const currentUserMessageIdRef = useRef<string | null>(null);
  const retryingRef = useRef(false);
  const createdConversationIdRef = useRef<string | null>(null);
  // Created on this socket and not yet offered to the conversation list.
  const unlistedConversationRef = useRef<string | null>(null);
  const setCurrentMessageId = useCallback((id: string | null) => {
    currentMessageIdRef.current = id;
  }, []);
  const currentGroupIdRef = useRef<string | null>(null);
  // The tool calls whose arguments are still streaming, by part index, so a turn
  // that ends before `tool_call` arrives can mark them unfinished.
  const streamingCallsRef = useRef<Map<number, string>>(new Map());
  // The streaming calls that draw, whose arguments are shown as they arrive.
  const visualCallsRef = useRef<Set<string>>(new Set());
  // Whether the next text delta opens a new model response, and so a new part.
  const newResponseRef = useRef(false);
  // Where the message stood when the current model request began.
  const responseMarkRef = useRef<MessageMark | null>(null);
  // Outbound queue: messages typed while agent is busy / socket offline. Held
  // here (not in the chat history) so the UI can surface them as cancellable
  // "pending" entries above the input. The ref is the source of truth for the
  // drainer effect; the parallel state triggers re-renders for the UI.
  const messageQueueRef = useRef<QueuedMessage[]>([]);
  const queueStopVersion = useRef(0);
  const [queuedMessages, setQueuedMessages] = useState<QueuedMessage[]>([]);
  const [sentTurnId, setSentTurnId] = useState<string | null>(null);
  // In the apps the queue is also the outbox: kept sealed on the device under the
  // conversation it was typed in, so closing the app or opening another thread
  // does not lose a message written without a network (#2097). In a browser tab
  // `keepOutbox` keeps nothing.
  const outboxForRef = useRef<string | null>(null);
  // The socket accepting a post does not mean the database did. Until the
  // room echoes it, restore it as unconfirmed if the app stops mid-send.
  const persistQueue = useCallback(() => {
    const room = outboxForRef.current;
    const pending = [...roomPendingRef.current.values()]
      .filter((post) => post.conversationId === room)
      .map((post) => ({ ...post.message, roomUnconfirmed: true }));
    void keepOutbox(room, [...pending, ...messageQueueRef.current]);
  }, []);
  const setQueue = useCallback(
    (next: QueuedMessage[]) => {
      messageQueueRef.current = next;
      setQueuedMessages([...next]);
      persistQueue();
    },
    [persistQueue],
  );
  // The queued message sent last, until `user_prompt` says the server saved it.
  // An `error` before then is a refusal of a message written nowhere else: it
  // goes back to the queue, marked, rather than leaving a question on screen
  // that a reload would show was never sent.
  const unconfirmedRef = useRef<{ message: QueuedMessage; bubbleId: string } | null>(null);
  // Bumped by a retry and by an outbox coming back from the device, neither of
  // which changes anything else the drainer watches.
  const [drainTick, setDrainTick] = useState(0);
  const queuedSendTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pauseQueued = useCallback(() => {
    queueStopVersion.current += 1;
    if (queuedSendTimer.current !== null) clearTimeout(queuedSendTimer.current);
    queuedSendTimer.current = null;
    setQueue(messageQueueRef.current.map((message) => ({ ...message, paused: true })));
  }, [setQueue]);

  const resumeQueued = useCallback(() => {
    setQueue(messageQueueRef.current.map(({ paused: _paused, ...message }) => message));
    setDrainTick((tick) => tick + 1);
  }, [setQueue]);

  const sessionReadyRef = useRef(true);
  const [sessionReady, setSessionReady] = useState(true);
  // Corrections sent into the running turn, until `steer_applied` says the model
  // has them, and questions asked beside it with their answers (#2087).
  const [steers, setSteers] = useState<SteerDraft[]>([]);
  const modelProfileRef = useRef<string | null>(null);
  // Read at send time like the model profile, and for the same reason: the queue
  // drainer sends a turn up to a minute later, and the frame must carry whatever
  // the control says when it actually leaves.
  const approvalModeRef = useRef<ApprovalMode>("follow_agent");
  // The agent the in-flight turn was addressed to, captured when the frame goes
  // out. A ref for the same reason `currentMessageIdRef` is one - the WS handler
  // reads it while stamping the assistant message - and captured rather than
  // read from the store at that moment, because switching agents while an answer
  // is streaming must not re-credit that answer to the newly picked agent.
  const turnAgentIdRef = useRef<string | null>(null);
  // The room's thread the in-flight turn was asked in: its answer is read there.
  const turnThreadRef = useRef<MessageReply | null>(null);
  const pendingFileRootRef = useRef<{
    root: string;
    account: string | null;
    organization: string | null;
  } | null>(null);
  const turnFileSourceRef = useRef<TurnFileSource | undefined>(undefined);
  // Which conversation this hook is about: the store's, or the one passed in before
  // the store has caught up. Computed once because three places need the same answer
  // - stamping a new message, recording what a turn cost, and deciding whether that
  // cost still belongs to what is on screen - and three copies of the fallback chain
  // is three chances for them to disagree.
  const activeConversationId = currentConversationIdFromStore || conversationId || null;
  const pendingNextSteps = useRef(new Map<string, NextStepEvent>());
  useEffect(() => {
    for (const [id, event] of pendingNextSteps.current) {
      if (event.conversation_id !== activeConversationId) {
        pendingNextSteps.current.delete(id);
      } else if (messages.some((message) => message.id === id)) {
        pendingNextSteps.current.delete(id);
        updateMessage(id, (message) => withNextSteps(message, event));
      }
    }
  }, [messages, activeConversationId, updateMessage]);

  const [isStopping, setIsStopping] = useState(false);
  const stoppingRef = useRef<
    | { kind: "parked" }
    | { kind: "socket"; conversationId: string | null; answerRequestId: string | null }
    | { kind: "attached"; conversationId: string; turnId: string }
    | null
  >(null);
  const settleSocketStop = useCallback(
    (confirmed: boolean) => {
      if (stoppingRef.current?.kind !== "socket") return;
      stoppingRef.current = null;
      setIsStopping(false);
      if (!confirmed) toast.error(t("stopUnconfirmed"));
    },
    [t],
  );
  const settleAttachedStop = useCallback((turnId?: string) => {
    const pending = stoppingRef.current;
    if (pending?.kind !== "attached" || (turnId !== undefined && pending.turnId !== turnId))
      return false;
    stoppingRef.current = null;
    setIsStopping(false);
    return true;
  }, []);
  useEffect(
    () => () => {
      stoppingRef.current = null;
    },
    [],
  );
  const [directApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  // Approval batches this hook has already offered, live or restored.
  // What keeps the restore effect below from re-opening a panel somebody is in
  // the middle of deciding: `sendResumeDecisions` clears the panel before the
  // steps stop reading `awaiting_approval`, which is exactly the state the
  // effect reads as "a reloaded parked run".
  const offeredApprovalBatchesRef = useRef<Set<string>>(new Set());
  const parkedApprovalReadsRef = useRef(new Map<string, Promise<ParkedCall[]>>());
  const decidedApprovalIdsRef = useRef(new Set<string>());
  // A room's answered calls by run, as everybody in it was told (#3902).
  const [roomDecisions, setRoomDecisions] = useState<Record<string, Record<string, RoomDecision>>>(
    {},
  );
  // A room can have several parked runs, including more than one we can answer.
  // Keep the first actionable run for the shared stop and queue controls.
  const [roomWaiting, setRoomWaiting] = useState<Record<string, PendingApproval>>({});
  const [roomReconnect, setRoomReconnect] = useState(0);
  const pendingApproval =
    directApproval ??
    Object.values(roomWaiting).find((panel) =>
      panel.actionRequests.some((request) => request.may_decide === true),
    ) ??
    null;
  const offerApproval = useCallback((panel: PendingApproval) => {
    if (inRoomRef.current) {
      setRoomWaiting((waiting) => ({ ...waiting, [panel.runId]: panel }));
    } else {
      setPendingApproval(panel);
    }
  }, []);
  const forgetWaiting = useCallback((runId: string) => {
    setRoomWaiting((waiting) => {
      if (!(runId in waiting)) return waiting;
      const { [runId]: _settled, ...rest } = waiting;
      return rest;
    });
  }, []);
  const terminalRunIdsRef = useRef(new Set<string>());
  const decidingApprovalRef = useRef<object | null>(null);
  const [continuingApproval, setContinuingApproval] = useState(false);
  const [resumingDelegations, setResumingDelegations] = useState<ReadonlySet<string>>(
    () => new Set(),
  );
  const [pendingQuestions, setPendingQuestions] = useState<AskUserQuestion[] | null>(null);
  const [submittingQuestions, setSubmittingQuestions] = useState(false);
  // A durable question resumes its parked run on this live socket. Delegate
  // questions belong to that running turn and use ask_user_response (#2064).
  // A run can park on several `ask_user` calls at once; their questions share
  // one card, and `calls` says how many of its answers belong to each.
  const [parkedQuestion, setParkedQuestion] = useState<{
    runId: string;
    calls: { toolCallId: string; count: number }[];
    messageId: string;
  } | null>(null);
  // Runs this hook has already put a parked question up for, as the approvals
  // ref above does for the same reason.
  const questionOfferedForRef = useRef<Set<string>>(new Set());
  const [questionRestoreTick, setQuestionRestoreTick] = useState(0);
  const parkedQuestionRunRef = useRef<string | null>(null);
  const answeringQuestionRef = useRef<object | null>(null);
  const liveQuestionRef = useRef(false);
  const runtimeQuestionIdRef = useRef<string | null>(null);
  const liveQuestionBatchId = useRef<string | null>(null);
  const [liveQuestionTarget, setLiveQuestionTarget] = useState<{
    id: string;
    messageId: string | null;
    toolCallIds: string[];
  } | null>(null);
  const liveQuestionSubmission = useRef<{
    requestId: string;
    messageId: string | null;
    questions: AskUserQuestion[];
    answers: AskUserAnswer[];
    toolCallIds: string[];
  } | null>(null);
  const pendingRunAnswerRef = useRef<{
    requestId: string;
    runId: string;
    stream: { started: boolean };
    accepted: () => void;
    resolve: (result: ResumedRun) => void;
    reject: (error: Error) => void;
  } | null>(null);
  const abandonRunAnswer = useCallback(() => {
    const pending = pendingRunAnswerRef.current;
    pendingRunAnswerRef.current = null;
    pending?.reject(new RunAnswerInterrupted());
  }, []);
  useEffect(
    () => () => {
      answeringQuestionRef.current = null;
      abandonRunAnswer();
    },
    [abandonRunAnswer],
  );
  // A run paused until the person connects one of their own services, or `null`.
  const [pendingConnection, setPendingConnection] = useState<ConnectionRequest | null>(null);
  const [pendingComputerAccess, setPendingComputerAccess] = useState<ComputerAccessRequest | null>(
    null,
  );
  const awaitingComputerRef = useRef(false);
  const continueAfterComputerRef = useRef<{ agentId: string | null } | null>(null);
  const computerRequestRef = useRef<ComputerAccessRequest | null>(null);
  // Whether a run on the server is still waiting on that card. Beside the state
  // because leaving the conversation takes the card down, and a run nobody
  // answers waits for as long as the socket stays open.
  const awaitingConnectionRef = useRef(false);
  // The delegations of the turn on screen, keyed by their own `task_id` and held
  // *outside* the assistant message on purpose.
  //
  // This is what fixes the teardown bug rather than working around it. `complete`
  // clears `currentMessageIdRef`, and a background delegation reports after the
  // parent's answer - so anything hung off the streaming message loses the last
  // thing a specialist said, silently, in exactly the case the delegation was
  // started to handle. Here the panels simply outlive `complete`, and each closes
  // on its own `subagent_complete`.
  const [delegations, setDelegations] = useState<Delegation[]>([]);
  const delegationMessageIdRef = useRef<string | null>(null);
  // The browses of the turn on screen, keyed by their own `call_id` and held
  // outside the assistant message for the reason the delegations above are: a
  // `browse_page` call outlives nothing here, but its finish frame can land
  // after `complete`, and anything hung off the streaming message would lose the
  // outcome - which for a browse is the whole answer.
  const [browses, setBrowses] = useState<Browse[]>([]);
  const [workspaceActivity, setWorkspaceActivity] = useState<WorkspaceActivity | null>(null);
  // A reconnect replays tool calls; it must not undo a person's dismissal.
  const seenWorkspaceCalls = useRef(new Set<string>());
  const replayingWorkspaceCall = useRef(false);
  const activityOwner = useAuthStore((state) => state.sessionOwnerId ?? state.user?.id ?? null);
  const activityActor = useAuthStore((state) => state.user?.id ?? null);
  const activityOrg = useOrgStore((state) => state.activeOrgId);
  const activityAgent = useAgentSelectionStore((state) => state.selectedAgentId);
  const activityContext = JSON.stringify([
    activityOwner,
    activityActor,
    activityOrg,
    activityAgent,
    workspaceTarget,
  ]);
  const [previousActivityContext, setPreviousActivityContext] = useState(activityContext);
  if (previousActivityContext !== activityContext) {
    setPreviousActivityContext(activityContext);
    setWorkspaceActivity(null);
  }
  // Selected rather than destructured, so a frame arriving does not re-render
  // this hook's whole tree every time the panel's own open state changes.
  //
  // Only `close`. Nothing here opens the panel: a browse shows itself as a card
  // in the transcript, and expanding it is somebody's decision rather than the
  // product's - a window opening over the conversation says watching the browser
  // matters more than reading the answer, which is true for about four seconds.
  const closeBrowserPanel = useBrowserPanelStore((state) => state.close);
  // The summary in flight, or `null`. Cleared by the finishing frame and by the
  // end of the turn: a `complete` that arrived without one - a run that failed
  // between the two - would otherwise leave the notice up until the next message.
  const [compacting, setCompacting] = useState<Compaction | null>(null);
  // The window that cannot work, or `null`. Held apart from `compacting` because
  // it outlives a turn: it describes what is configured, and clearing it when the
  // turn ends would flash the one message that explains why nothing happened.
  const [compactionImpossible, setCompactionImpossible] = useState<Compaction | null>(null);
  // Whether the run's sandbox is still being opened. The first session after an
  // update builds the runtime's image on the host, which is minutes during which no
  // token and no tool step arrives (#2222). Cleared by the next tool result and by
  // the end of the turn, which is when the session is known to be open or gone.
  const [sandboxPreparing, setSandboxPreparing] = useState(false);
  // The agent's personal MCP services this person cannot reach, for the turn on
  // screen. Cleared when the next question is sent: the card belongs beside the
  // answer that says the agent could not reach them.
  const [personalGaps, setPersonalGaps] = useState<PersonalServiceGap[]>([]);
  // A turn whose socket went away, until something resolves it. Two jobs: it is
  // the notice the composer draws instead of a spinner nothing will ever stop,
  // and it holds the outbound queue - the turn is still being written under a
  // socket this client no longer has, and a queued message sent now would run a
  // second turn against a history missing the first one's answer.
  //
  // The conversation it happened in, not a boolean: a value from the thread
  // somebody just left is not a value about this one, and `lastUsage` draws that
  // same line for the same reason. Wrapped rather than a bare id because a turn
  // can be interrupted before its conversation has one - the first question of a
  // new thread - and `null` there means "this new conversation", not "nothing".
  const [interruptedFor, setInterruptedFor] = useState<ConversationRef | null>(null);
  // The same turn, after the reader decided not to wait for it. The queue is
  // released - that was their call - and the notice stays, saying the earlier
  // answer is still being written and will arrive in the transcript out of
  // order. Without it, that answer lands after the later question with nothing
  // anywhere having said it would.
  // A *set*, because a reader can leave one detached turn behind and collect
  // another: interrupted in A, ask something else, switch to B, dropped again.
  // One slot would have taken A's warning down while A's answer was still on
  // its way, which is the one thing that warning exists to say.
  const [detachedThreads, setDetachedThreads] = useState<ReadonlySet<string | null>>(
    () => new Set(),
  );
  // Which conversation the drop happened in, or `null` for no drop at all. Read
  // on the way back up, in a ref because the flip to disconnected and the flip
  // to connected are two runs of one effect and `isProcessing` has been cleared
  // in between.
  const interruptedRef = useRef<ConversationRef | null>(null);
  // The thread whose notice is up, mirroring `interruptedFor`. `doSend` reads it
  // to move the notice from "still waiting" to "still coming"; it is not state,
  // because reaching for state inside a setter's updater is how a side effect
  // ends up running twice.
  const interruptedForRef = useRef<ConversationRef | null>(null);
  // A new saved segment must land after the drop. A run may already have saved
  // an ask_user segment before its continuation loses the socket.
  const finishedWhenInterrupted = useRef(0);
  const savedBeforeDropRef = useRef<ReadonlySet<string>>(new Set());
  // The question of the turn the drop interrupted. Its saved row carries the
  // turn's run, and an answer of that run is what lands it - not any answer in
  // the thread, which another turn still being written can save first.
  const droppedPromptRef = useRef<string | null>(null);
  // Both notices belong to the thread the turn was interrupted in. Opening
  // another one while a reconnect is in flight used to draw the notice over a
  // thread that was never interrupted, and re-read that thread instead of the
  // one still being written.
  const interrupted = interruptedFor !== null && interruptedFor.id === activeConversationId;
  const detachedTurnPending = detachedThreads.has(activeConversationId);
  // Conversations somebody left while their agent was still answering. The turn
  // goes on without them - see the switch below - and lands in the transcript
  // when it finishes, which is what coming back to one of these says.
  const [leftRunning, setLeftRunning] = useState<ReadonlySet<string>>(() => new Set());
  // The conversation whose turn this tab is following from another socket's
  // frames (`turn_attached`), or null. Its end is a re-read, not a `complete`.
  const followingRef = useRef<string | null>(null);
  const followedTurnIdRef = useRef<string | undefined>(undefined);
  const [followed, setFollowed] = useState<{ conversation: string; owned: boolean } | null>(null);
  const setFollowing = useCallback((conversation: string | null, turnId?: string) => {
    followingRef.current = conversation;
    followedTurnIdRef.current = turnId;
    setFollowed(conversation === null ? null : { conversation, owned: turnId !== undefined });
  }, []);
  const streamedResumesRef = useRef(new Set<string>());
  const resumedRunIdRef = useRef<string | undefined>(undefined);
  // A turn announced for a conversation other than the one on screen, whose
  // frames are dropped until it ends or another is followed.
  const declinedRef = useRef<string | null>(null);
  // Whether this tab is writing a turn, readable from the frame handler.
  const processingRef = useRef(isProcessing);
  useEffect(() => {
    processingRef.current = isProcessing;
  }, [isProcessing]);
  // Who else has this conversation open, as its room last said - see `presence`.
  const [present, setPresent] = useState<{ conversationId: string; people: ChatPerson[] }>();
  // Who else is writing a message here, each until a while after their last
  // keystroke was heard - see `typing`.
  const [typing, setTyping] = useState<TypingPerson[]>([]);
  const typingSentAt = useRef(0);
  const leftTurnPending = activeConversationId !== null && leftRunning.has(activeConversationId);
  // Say in the list of conversations that this one is being answered, from the
  // moment the question goes rather than from whenever the server's next listing
  // arrives (`useWorkingStore`). Stamped once per turn, so a conversation named
  // mid-turn keeps the time the question was asked.
  const turnStartedAt = useRef<string | null>(null);
  const startWorking = useWorkingStore((state) => state.start);
  const stopWorking = useWorkingStore((state) => state.stop);
  const handOffWorking = useWorkingStore((state) => state.handOff);
  useEffect(() => {
    if (!isProcessing) {
      turnStartedAt.current = null;
      return;
    }
    // Attached turns already have a server start time; do not replace it with
    // the moment this browser reopened their conversation.
    if (followingRef.current !== null) return;
    turnStartedAt.current ??= new Date().toISOString();
    if (activeConversationId === null) return;
    startWorking(activeConversationId, turnStartedAt.current);
    return () => stopWorking(activeConversationId);
  }, [isProcessing, activeConversationId, startWorking, stopWorking]);

  const setWaiting = useWorkingStore((state) => state.setWaiting);
  const waitingStatus = pendingQuestions?.length
    ? "awaiting_answer"
    : pendingApproval
      ? "awaiting_approval"
      : null;
  useEffect(() => {
    if (activeConversationId === null) return;
    setWaiting(activeConversationId, waitingStatus);
    return () => setWaiting(activeConversationId, null);
  }, [activeConversationId, waitingStatus, setWaiting]);

  /**
   * Re-read what the whole thread has cost, after a turn has added to it.
   *
   * Re-read rather than accumulated. Money is the one number a client must not
   * compute a second way — and the obvious arithmetic is wrong here anyway: a run
   * that parked reports its cost so far, and the resume reports the run's total,
   * so adding both counts the approved half twice.
   *
   * `limit=1` because only `cost` is wanted; it is a sum over the whole
   * conversation regardless of the page asked for. Never raises: a total that
   * could not be refreshed goes on showing the one from the transcript load,
   * which is stale rather than wrong, and losing an answer to a failed
   * accounting read would be the worse trade.
   */
  const refreshConversationCost = useCallback(async () => {
    // From the store rather than the render closure, for the same reason the
    // usage above is: a turn that created the conversation learns its id in this
    // same handler, and the closure still holds `null`.
    const id = conversationApi.getState().currentConversationId ?? activeConversationId;
    if (id === null) return;
    const account = useAuthStore.getState().user?.id;
    const organization = useOrgStore.getState().activeOrgId;
    try {
      const page = await apiClient.get<{ cost: ConversationCost | null }>(
        `/conversations/${id}/messages?skip=0&limit=1`,
      );
      // Only if the reader is still looking at the thread it was asked about.
      if (
        conversationApi.getState().currentConversationId === id &&
        useAuthStore.getState().user?.id === account &&
        useOrgStore.getState().activeOrgId === organization
      )
        setCurrentCost(page.cost);
    } catch {
      // Deliberately silent: see above.
    }
  }, [activeConversationId, setCurrentCost, conversationApi]);

  /** Put an agent's unanswered question back in front of its person (#2064). */
  const offerParkedQuestion = useCallback(
    (asked: ParkedQuestion[], runId: string, messageId: string | null) => {
      questionOfferedForRef.current.add(runId);
      parkedQuestionRunRef.current = runId;
      liveQuestionRef.current = false;
      runtimeQuestionIdRef.current = null;
      // Every call the run is waiting on, not the first: the backend answers a
      // call left out as declined, so offering one put words the person never
      // chose into the others.
      const anchorId = messageId ?? `question-run:${runId}`;
      if (
        messageId === null &&
        !chatApi.getState().messages.some((message) => message.id === anchorId)
      ) {
        // A linked older question owns its own turn; never borrow the latest
        // answer's identity. The normal continuation reconciliation replaces
        // this anchor by the real saved turn when older history is loaded.
        addMessage({
          id: anchorId,
          role: "assistant",
          content: "",
          timestamp: new Date(),
          conversationId: activeConversationId ?? undefined,
          runId,
          runWaitingFor: "answer",
          isLocalContinuation: true,
          toolCalls: asked.map((question) => ({
            id: question.tool_call_id,
            name: "ask_user_question",
            args: { questions: question.questions },
            status: "awaiting_answer",
          })),
        });
      }
      setPendingQuestions(asked.flatMap((question) => toAskUserQuestions(question.questions)));
      setParkedQuestion({
        runId,
        calls: asked.map((question) => ({
          toolCallId: question.tool_call_id,
          count: question.questions.length,
        })),
        messageId: anchorId,
      });
    },
    [activeConversationId, addMessage, chatApi],
  );

  // A turn that ended is running nothing, so every call still out ends with it.
  // Not only the ones whose arguments were streaming: a call whose `tool_call`
  // arrived and whose `tool_result` never did is `running`, and left so it spun
  // "Running…" under a finished answer until a reload (#2149) - a colleague asked
  // a moment before a stop, a planning step in a turn that failed. A parked call
  // is `awaiting_approval` by now, and a question answered on this socket has its
  // result, so neither is touched.
  const abandonOpenCalls = useCallback(
    (messageId: string) => {
      streamingCallsRef.current.clear();
      const message = chatApi.getState().messages.find((m) => m.id === messageId);
      for (const call of message?.toolCalls ?? []) {
        if (call.status === "pending" || call.status === "running") {
          if (visualCallsRef.current.delete(call.id)) dropVisualArgs(call.id);
          updateToolCallPart(messageId, call.id, { status: "unfinished" });
        }
      }
    },
    [updateToolCallPart, chatApi],
  );

  const queryClient = useQueryClient();

  const handleWebSocketMessage = useCallback(
    (event: MessageEvent) => {
      const wsEvent: WSEvent = JSON.parse(event.data);
      // The frames of a turn this tab declined to follow: a teammate's, in a room
      // the tab has just left - another chat opened before the server heard.
      // Drawn, they would land in the chat on screen.
      if (
        declinedRef.current !== null &&
        TURN_FRAMES.has(wsEvent.type) &&
        !processingRef.current &&
        followingRef.current === null
      ) {
        return;
      }

      // Buffered model frames may arrive after confirmation; only persistence and the
      // terminal frame may still settle the stopped turn.
      if (
        stopConfirmedRef.current &&
        !processingRef.current &&
        TURN_FRAMES.has(wsEvent.type) &&
        wsEvent.type !== "complete"
      )
        return;

      // Opens the turn's message. It used to close a previous one first, which is
      // no longer reachable and would be the wrong place for it if it were: every
      // caller now opens a message only when the turn has none, and what ends the
      // previous turn is `complete`, `final_result`, `error`, a stop, or the next
      // question - see `doSend`.
      const createNewMessage = (content: string): string => {
        const newMsgId = clientId();
        const effectiveConversationId =
          conversationApi.getState().currentConversationId ?? activeConversationId ?? undefined;
        addMessage({
          id: newMsgId,
          role: "assistant",
          content,
          timestamp: new Date(),
          isStreaming: true,
          toolCalls: [],
          parts: content === "" ? [] : undefined,
          groupId: currentGroupIdRef.current || undefined,
          conversationId: effectiveConversationId,
          isTemporaryId: true,
          agentId: turnAgentIdRef.current ?? undefined,
          runId: resumedRunIdRef.current,
          fileSource: turnFileSourceRef.current,
          replyTo: turnThreadRef.current ?? undefined,
        });
        setCurrentMessageId(newMsgId);
        return newMsgId;
      };

      const unlisted = unlistedConversationRef.current;
      if (unlisted !== null && LISTABLE_AFTER.has(wsEvent.type)) {
        unlistedConversationRef.current = null;
        onConversationListable?.(unlisted);
      }

      switch (wsEvent.type) {
        case "user_prompt": {
          turnFileSourceRef.current = turnFileSourceFromEvent(wsEvent.data);
          if (
            turnFileSourceRef.current?.kind === "local" &&
            pendingFileRootRef.current !== null &&
            pendingFileRootRef.current.account === (useAuthStore.getState().user?.id ?? null) &&
            pendingFileRootRef.current.organization === useOrgStore.getState().activeOrgId
          ) {
            useWorkOnStore
              .getState()
              .rememberFileRoot(turnFileSourceRef.current.id, pendingFileRootRef.current.root);
          }
          pendingFileRootRef.current = null;
          unconfirmedRef.current = null;
          const { message_id } = wsEvent.data as { message_id?: string | null };
          const id = currentUserMessageIdRef.current;
          if (id && message_id) {
            updateMessage(id, (message) => ({
              ...message,
              id: message_id,
              isTemporaryId: false,
              renderKey: message.renderKey ?? id,
            }));
            if (turnThreadRef.current?.messageId === id)
              turnThreadRef.current = questionReply(message_id);
            currentUserMessageIdRef.current = null;
          }
          break;
        }
        // The reader came back to a conversation whose agent is still answering,
        // under a socket this tab no longer holds - another chat was opened, the
        // page reloaded. The server sends the turn so far and then the rest as it
        // comes, and every frame after this one is drawn exactly as a live turn's.
        case "turn_attached": {
          const { conversation_id, turn_id } = wsEvent.data as {
            conversation_id: string;
            turn_id?: string;
          };
          if (conversation_id !== activeConversationId) {
            declinedRef.current = conversation_id;
            break;
          }
          if (
            stoppingRef.current?.kind === "socket" &&
            stoppingRef.current.answerRequestId === null
          )
            settleSocketStop(false);
          declinedRef.current = null;
          setFollowing(conversation_id, turn_id);
          // Attachment replays the turn from its beginning. A local bubble left
          // by the previous socket is that same unsaved stream, not another answer
          // - still streaming when another chat was opened, or ended on screen by
          // a drop (`socketDropped`) when this socket is the one coming back.
          for (const message of chatApi.getState().messages) {
            if (
              message.conversationId === conversation_id &&
              message.role === "assistant" &&
              message.isTemporaryId &&
              (message.isStreaming || message.socketDropped) &&
              !message.isLocalContinuation
            ) {
              chatApi.getState().removeMessage(message.id);
            }
          }
          // Following the turn again: its end re-reads the transcript like any
          // followed turn's, so there is nothing left to say about the drop.
          if (interruptedForRef.current?.id === conversation_id) {
            interruptedForRef.current = null;
            droppedPromptRef.current = null;
            setInterruptedFor(null);
          }
          resumedRunIdRef.current = undefined;
          stoppedMessageIdRef.current = null;
          stopConfirmedRef.current = false;
          setCurrentMessageId(null);
          setLeftRunning((threads) => withoutThread(threads, conversation_id));
          setIsProcessing(true);
          break;
        }

        // A turn somebody else in the room asked: their question, drawn before the
        // answer that follows it. Skipped when the transcript already holds it -
        // a person who came back mid-turn read it there.
        case "background_task_turn": {
          const data = wsEvent.data as {
            conversation_id: string;
            agent_id: string;
            resumed_run_id?: string;
            reply_to?: WireReply | null;
          };
          const pendingAnswer = pendingRunAnswerRef.current;
          const direct =
            pendingAnswer !== null &&
            data.conversation_id === activeConversationId &&
            data.resumed_run_id === pendingAnswer.runId;
          if (direct) {
            // Earlier buffered frames still belong to the followed turn. This
            // server marker is where our own admitted continuation begins.
            pendingAnswer.stream.started = true;
            pendingAnswer.accepted();
            setFollowing(null);
            if (currentMessageIdRef.current !== null) {
              updateMessage(currentMessageIdRef.current, (message) => ({
                ...message,
                isStreaming: false,
              }));
              abandonOpenCalls(currentMessageIdRef.current);
            }
            setCurrentMessageId(null);
            processingRef.current = true;
            setIsProcessing(true);
            sessionReadyRef.current = false;
            setSessionReady(false);
          }
          if (followingRef.current === data.conversation_id || direct) {
            turnAgentIdRef.current = data.agent_id;
            // Older servers omitted the thread. Only then consult loaded history,
            // which may no longer include the original segment after a reload.
            const resumedRun = data.resumed_run_id;
            turnThreadRef.current = null;
            if (inRoomRef.current && resumedRun) {
              turnThreadRef.current =
                data.reply_to === undefined
                  ? (chatApi
                      .getState()
                      .messages.findLast(
                        (message) => message.runId === resumedRun && message.replyTo,
                      )?.replyTo ?? null)
                  : (replyFromWire(data.reply_to) ?? null);
            }
            if (data.resumed_run_id) {
              streamedResumesRef.current.add(data.resumed_run_id);
              resumedRunIdRef.current = data.resumed_run_id;
              setPendingApproval((current) =>
                current?.runId === data.resumed_run_id ? null : current,
              );
              forgetWaiting(data.resumed_run_id);
              if (parkedQuestionRunRef.current === data.resumed_run_id) {
                setPendingQuestions(null);
                setParkedQuestion(null);
                parkedQuestionRunRef.current = null;
              }
              chatApi.getState().updateMessagesWhere(
                (message) => message.runId === data.resumed_run_id && !!message.isStreaming,
                (message) => ({ ...message, isStreaming: false }),
              );
            }
          }
          break;
        }
        case "room_removed": {
          const data = wsEvent.data as { conversation_id: string; message_ids: string[] };
          if (conversationApi.getState().currentConversationId === data.conversation_id)
            removeFromRoom(chatApi.getState(), conversationApi.getState(), data.message_ids);
          forgetRoomQuotes(queryClient, data.conversation_id);
          break;
        }
        case "room_listening": {
          // Written after the transcript was read and before the room was heard here.
          const { conversation_id, message_id } = wsEvent.data as {
            conversation_id: string;
            message_id: string;
          };
          const drawn = chatApi.getState().messages;
          if (
            conversationApi.getState().currentConversationId === conversation_id &&
            !drawn.some((one) => one.isStreaming || (one.persistedId ?? one.id) === message_id)
          )
            onTurnInterrupted?.();
          break;
        }
        case "room_activity": {
          const { conversation_id } = wsEvent.data as { conversation_id: string };
          void queryClient.invalidateQueries({ queryKey: qk.rooms.activityOf(conversation_id) });
          break;
        }
        case "room_read": {
          const { conversation_id, reader } = wsEvent.data as {
            conversation_id: string;
            reader: RoomReader;
          };
          if (reader.user_id !== useAuthStore.getState().user?.id)
            queryClient.setQueriesData<RoomActivity>(
              { queryKey: qk.rooms.activityOf(conversation_id) },
              (now) => now && withReader(now, reader),
            );
          break;
        }
        case "room_reactions": {
          const data = wsEvent.data as {
            conversation_id: string;
            message_id: string;
            reactions: ChatMessage["reactions"];
          };
          if (conversationApi.getState().currentConversationId === data.conversation_id)
            updateMessage(data.message_id, (row) =>
              row.roomRemoved ? row : { ...row, reactions: data.reactions },
            );
          break;
        }
        case "room_message": {
          const data = wsEvent.data as { conversation_id: string; message: RawMessage };
          const wire = data.message;
          const writer = wire.sender?.user_id;
          // Their message is here, so they are no longer writing it.
          if (writer) setTyping((list) => list.filter((entry) => entry.person.user_id !== writer));
          if (
            wire.client_message_id &&
            writer === useAuthStore.getState().user?.id &&
            roomPendingRef.current.get(wire.client_message_id)?.conversationId ===
              data.conversation_id
          ) {
            roomPendingRef.current.delete(wire.client_message_id);
            if (outboxForRef.current === data.conversation_id) persistQueue();
          }
          if (conversationApi.getState().currentConversationId !== data.conversation_id) break;
          if (chatApi.getState().messages.some((message) => message.id === wire.id)) {
            if (wire.room_removed)
              removeFromRoom(chatApi.getState(), conversationApi.getState(), [wire.id]);
            break;
          }
          const local = wire.client_message_id
            ? chatApi
                .getState()
                .messages.find(
                  (message) =>
                    message.isTemporaryId &&
                    message.clientMessageId === wire.client_message_id &&
                    message.sender?.user_id === writer,
                )
            : undefined;
          if (local) {
            updateMessage(local.id, (message) => ({
              ...message,
              id: wire.id,
              isTemporaryId: false,
              renderKey: message.renderKey ?? message.id,
            }));
            if (wire.room_removed)
              removeFromRoom(chatApi.getState(), conversationApi.getState(), [wire.id]);
            break;
          }
          addMessage({
            ...conversationMessageToChatMessage(wire),
            conversationId: data.conversation_id,
          });
          onRoomMessageHeardRef.current?.(data.conversation_id);
          break;
        }
        case "turn_prompt": {
          const data = wsEvent.data as {
            conversation_id: string;
            room_removed?: boolean;
            message_id: string | null;
            client_message_id?: string | null;
            content: string;
            sender: ChatPerson;
            files?: RawMessage["files"];
            mentions?: Mentionable[];
            reply_to?: WireReply | null;
            agent_id?: string;
          };
          // Their message is here, so they are no longer writing it.
          setTyping((list) => list.filter((entry) => entry.person.user_id !== data.sender.user_id));
          if (followingRef.current !== data.conversation_id) break;
          // The answer that follows is this agent's: its face and name from the start.
          turnAgentIdRef.current = data.agent_id ?? null;
          turnFileSourceRef.current = turnFileSourceFromEvent(wsEvent.data);
          const id = data.message_id ?? clientId();
          // And in a room, in the thread it was asked in, or under the question itself.
          turnThreadRef.current = inRoomRef.current
            ? (replyFromWire(data.reply_to) ?? questionReply(id))
            : null;
          if (chatApi.getState().messages.some((message) => message.id === id)) {
            if (data.room_removed)
              removeFromRoom(chatApi.getState(), conversationApi.getState(), [id]);
            break;
          }
          const local = data.client_message_id
            ? chatApi
                .getState()
                .messages.find(
                  (message) =>
                    message.role === "user" &&
                    message.isTemporaryId &&
                    message.clientMessageId === data.client_message_id &&
                    message.conversationId === data.conversation_id &&
                    message.sender?.user_id === data.sender.user_id,
                )
            : undefined;
          if (local) {
            updateMessage(local.id, (message) => ({
              ...message,
              id: data.message_id ?? message.id,
              isTemporaryId: data.message_id === null,
              renderKey: message.renderKey ?? message.id,
            }));
            if (data.room_removed)
              removeFromRoom(chatApi.getState(), conversationApi.getState(), [id]);
            break;
          }
          addMessage({
            id,
            ...(data.room_removed && { roomRemoved: true }),
            clientMessageId: data.client_message_id ?? undefined,
            isTemporaryId: data.message_id === null,
            role: "user",
            content: data.content,
            timestamp: new Date(),
            conversationId: data.conversation_id,
            sender: data.sender,
            files: data.files?.length ? data.files : undefined,
            fileIds: data.files?.length ? data.files.map((file) => file.id) : undefined,
            mentions: data.mentions?.length ? data.mentions : undefined,
            replyTo: replyFromWire(data.reply_to),
          });
          break;
        }

        // Another agent answers the same message next: one the person named too, or
        // one the agent before passed the turn to. Its answer is a bubble of its
        // own, under that agent's face, in the turn this tab writes or follows.
        case "turn_passed": {
          const data = wsEvent.data as {
            conversation_id: string | null;
            agent_id: string;
            reply_to?: WireReply | null;
          };
          const writing =
            followingRef.current === null &&
            (data.conversation_id === null ||
              data.conversation_id ===
                (conversationApi.getState().currentConversationId ?? activeConversationId));
          if (!writing && followingRef.current !== data.conversation_id) break;
          turnAgentIdRef.current = data.agent_id;
          turnThreadRef.current = inRoomRef.current ? (replyFromWire(data.reply_to) ?? null) : null;
          resumedRunIdRef.current = undefined;
          if (currentMessageIdRef.current !== null) {
            updateMessage(currentMessageIdRef.current, (message) => ({
              ...message,
              isStreaming: false,
            }));
            abandonOpenCalls(currentMessageIdRef.current);
          }
          setCurrentMessageId(null);
          processingRef.current = true;
          setIsProcessing(true);
          break;
        }

        // Who has this conversation open now: its room says so whenever somebody
        // comes or goes.
        case "presence": {
          const data = wsEvent.data as { conversation_id: string; people: ChatPerson[] };
          setPresent({ conversationId: data.conversation_id, people: data.people });
          // Somebody who closed the chat is not writing in it any more.
          const here = new Set(data.people.map((person) => person.user_id));
          setTyping((list) => list.filter((entry) => here.has(entry.person.user_id)));
          break;
        }

        // Somebody else in the room pressed a key, as a messenger says "Anna is
        // typing": shown until a while after the last one, renewed by the next.
        case "typing": {
          const data = wsEvent.data as {
            conversation_id: string;
            person: ChatPerson;
            thread_id?: string;
          };
          const entry: TypingPerson = {
            threadId: data.thread_id,
            conversationId: data.conversation_id,
            person: data.person,
            until: Date.now() + TYPING_SHOWN_MS,
          };
          setTyping((list) => [
            ...list.filter((other) => other.person.user_id !== data.person.user_id),
            entry,
          ]);
          break;
        }

        // The followed turn is over and saved. The transcript is read again so the
        // stored answer - its id, its cost, its rating - replaces the one drawn
        // from the frames.
        case "turn_followed_to_end": {
          const { conversation_id, parked, run_id, stopped, turn_id } = wsEvent.data as {
            conversation_id: string;
            parked?: boolean;
            run_id?: string;
            stopped?: boolean;
            turn_id?: string;
          };
          declinedRef.current = null;
          if (
            followingRef.current !== conversation_id ||
            (turn_id !== undefined && turn_id !== followedTurnIdRef.current)
          )
            break;
          if (run_id) useWorkingStore.getState().finish(conversation_id, run_id);
          else if (parked) useWorkingStore.getState().settle(conversation_id);
          const pending = stoppingRef.current;
          const confirmed =
            stopped === true && turn_id !== undefined && turn_id === followedTurnIdRef.current;
          if (pending?.kind === "attached" && pending.conversationId === conversation_id) {
            settleAttachedStop();
            if (!confirmed) toast.error(t("stopUnconfirmed"));
          }
          setFollowing(null);
          resumedRunIdRef.current = undefined;
          if (currentMessageIdRef.current) {
            // The follower also ends when its writer vanishes. No terminal
            // run or saved row means the fragment still needs reconciliation.
            const partial = chatApi
              .getState()
              .messages.find((m) => m.id === currentMessageIdRef.current);
            const lost =
              !run_id && !parked && !stopped && partial?.isTemporaryId && !partial.runFailed;
            if (lost) pauseQueued();
            updateMessage(currentMessageIdRef.current, (msg) => ({
              ...msg,
              isStreaming: false,
              ...(lost ? { socketDropped: true } : {}),
              ...(confirmed ? { wasStopped: true } : {}),
            }));
            abandonOpenCalls(currentMessageIdRef.current);
          }
          if (confirmed) setDelegations(closeOpenDelegations);
          setCurrentMessageId(null);
          setIsProcessing(false);
          setCompacting(null);
          // The answer is in the open room, read as it was written.
          if (inRoomRef.current) onRoomMessageHeardRef.current?.(conversation_id);
          onTurnInterrupted?.();
          break;
        }

        case "turn_stop_failed": {
          const { conversation_id, turn_id } = wsEvent.data as {
            conversation_id: string;
            turn_id: string;
          };
          if (conversation_id === activeConversationId && settleAttachedStop(turn_id)) {
            toast.error(t("failedStopTurn"));
          }
          break;
        }

        case "mentions_unreached": {
          // The message went out; these people cannot open the chat and were not told.
          const { conversation_id, names, people } = wsEvent.data as {
            conversation_id: string;
            names: string[];
            people: UnreachedPerson[];
          };
          if (onMentionsUnreachedRef.current?.(conversation_id, people)) break;
          toast.warning(t("mentions.unreached", { names: names.join(", "), count: names.length }));
          break;
        }

        case "conversation_created": {
          const { conversation_id } = wsEvent.data as { conversation_id: string };
          // The settings popover may be closed: filing a draft's local target
          // belongs to the chat lifecycle, before another turn can be sent.
          useWorkOnStore.getState().adopt(conversation_id);
          createdConversationIdRef.current = conversation_id;
          unlistedConversationRef.current = conversation_id;
          attachedRef.current = conversation_id;
          if (conversationApi.getState().currentConversationId === null) {
            adoptCreatedConversation(conversation_id);
          } else {
            setCurrentConversationId(conversation_id);
          }
          // Reflect the new ID in the URL so the page is refreshable + shareable.
          if (!scoped) setUrlParam("id", conversation_id);
          const { updateMessagesWhere } = chatApi.getState();
          updateMessagesWhere(
            (msg) => !msg.conversationId,
            (msg) => ({ ...msg, conversationId: conversation_id }),
          );
          onConversationCreated?.(conversation_id);
          break;
        }

        case "next_steps": {
          const data = nextStepEvent(wsEvent.data);
          const current = conversationApi.getState().currentConversationId ?? activeConversationId;
          if (!data || data.conversation_id !== current) break;
          void refreshConversationCost();
          if (data.steps.length === 0) break;
          if (chatApi.getState().messages.some((message) => message.id === data.message_id)) {
            updateMessage(data.message_id, (message) => withNextSteps(message, data));
          } else {
            // A very fast helper may finish before message_saved renames the bubble.
            if (pendingNextSteps.current.size >= 20) pendingNextSteps.current.clear();
            pendingNextSteps.current.set(data.message_id, data);
          }
          break;
        }

        case "message_saved": {
          const { message_id, run_id, run_status } = wsEvent.data as {
            message_id: string;
            run_id?: string;
            run_status?: string;
          };
          if (run_id && run_status && run_status !== "awaiting_approval") {
            setPendingApproval((current) => (current?.runId === run_id ? null : current));
            forgetWaiting(run_id);
          }
          if (
            run_id &&
            run_status &&
            !["awaiting_approval", "awaiting_answer", "running"].includes(run_status)
          ) {
            terminalRunIdsRef.current.add(run_id);
            if (run_status !== "completed") continueAfterComputerRef.current = null;
            if (parkedQuestionRunRef.current === run_id) {
              setPendingQuestions(null);
              setParkedQuestion(null);
              parkedQuestionRunRef.current = null;
            }
          }
          // A worker can park again without sending tool_approval_required.
          // Recover the exact calls from /parked, just as on a transcript reload.
          const saved = (msg: ChatMessage): ChatMessage => ({
            ...msg,
            id: message_id,
            isTemporaryId: false,
            renderKey: msg.renderKey ?? msg.id,
            runId: run_id ?? msg.runId,
            ...(run_status === "cancelled" ? { wasStopped: true } : {}),
            runWaitingFor: !run_status
              ? msg.runWaitingFor
              : run_status === "awaiting_approval"
                ? "approval"
                : run_status === "awaiting_answer"
                  ? "answer"
                  : undefined,
          });
          const target = currentMessageIdRef.current ?? stoppedMessageIdRef.current;
          if (target) {
            setParkedQuestion((question) =>
              question?.messageId === target ? { ...question, messageId: message_id } : question,
            );
            setLiveQuestionTarget((question) =>
              question?.messageId === target ? { ...question, messageId: message_id } : question,
            );
            updateMessage(target, saved);
            // And point the ref at it. Everything after this - `complete` writing
            // what the turn cost, an `error` marking the message failed - addresses
            // the message through this ref, and a ref still holding the temporary id
            // addresses a message that no longer exists. The cost was being written
            // to nothing, so it appeared only after a reload fetched it from the row.
            if (currentMessageIdRef.current) setCurrentMessageId(message_id);
            if (stoppedMessageIdRef.current === target) stoppedMessageIdRef.current = message_id;
          } else {
            // This handles cases where currentMessageId was already cleared
            const messages = chatApi.getState().messages;
            const lastTemp = [...messages]
              .reverse()
              .find((msg) => msg.role === "assistant" && !!msg.isTemporaryId);
            if (lastTemp) {
              updateMessage(lastTemp.id, saved);
            }
          }
          // Whichever branch renamed the bubble, the row exists now - and with
          // it the only record of which agent answered here.
          onTurnSaved?.();
          break;
        }

        case "model_setup_required": {
          const data = wsEvent.data;
          if (
            !data ||
            typeof data !== "object" ||
            !("agent_id" in data) ||
            !("text" in data) ||
            typeof data.agent_id !== "string" ||
            typeof data.text !== "string"
          )
            break;
          const agentId = data.agent_id;
          const text = data.text;
          turnAgentIdRef.current = agentId;
          const id = createNewMessage(text);
          updateMessage(id, (message) => ({
            ...message,
            parts: [
              { id: `${id}-text`, type: "text", content: text },
              { id: `${id}-setup`, type: "model_setup", setupAgentId: agentId },
            ],
            animateSetupReply: true,
            isStreaming: false,
          }));
          break;
        }

        case "model_request_start": {
          // One bubble per turn, not per model request.
          //
          // A multi-step turn makes a request per tool round, and opening a message
          // on each one split a single answer across several: a turn that drew three
          // charts arrived as four bubbles, each with its own avatar and its own
          // timestamp. The tool steps were scattered one per message, so `runsOf`
          // had nothing consecutive to gather onto a rail and the run never reached
          // the two steps `AgentSteps` needs to say "Done".
          //
          // It also produced a turn the backend could not match. One turn is one
          // `messages` row, so `message_saved` renamed one bubble to the real id and
          // the rest kept a temporary one forever - no cost, no rating, and they
          // disappeared on reload when the single stored row replaced all four.
          // That is the difference between the live transcript and the reloaded one.
          //
          // A turn ends at `complete`, which clears the ref. So this opens a message
          // when a turn has none and appends to it for every round after the first,
          // exactly as `thinking_delta` below already did.
          if (!currentMessageIdRef.current) {
            createNewMessage("");
          }
          const opened = chatApi
            .getState()
            .messages.find((m) => m.id === currentMessageIdRef.current);
          responseMarkRef.current = opened ? messageMark(opened) : null;
          // Part indices restart with every model response.
          streamingCallsRef.current.clear();
          // And its text is its own part. Two responses used to meet only across
          // a tool step; a tool run in the background answers as a message, so
          // what was written while it ran and after it returned met mid-word
          // (#2108) - the stored transcript splits them the same way.
          newResponseRef.current = true;
          break;
        }

        case "response_replaced": {
          const id = currentMessageIdRef.current;
          const mark = responseMarkRef.current;
          if (id && mark) {
            const dropped =
              chatApi
                .getState()
                .messages.find((m) => m.id === id)
                ?.toolCalls?.slice(mark.toolCalls) ?? [];
            for (const call of dropped)
              if (visualCallsRef.current.delete(call.id)) dropVisualArgs(call.id);
            rewindMessage(id, mark);
          }
          streamingCallsRef.current.clear();
          newResponseRef.current = true;
          break;
        }

        case "part_start": {
          // A tool call opening. Its arguments stream before `tool_call` exists, and
          // a `write_file` carrying a whole report can take minutes to write them -
          // time the chat used to spend showing nothing but a cursor. So the step is
          // drawn now, as `pending`, and `tool_call` fills it in.
          const {
            index,
            tool_name,
            tool_call_id,
            tool_id,
            presentation_kind,
            ui_visibility,
            args_delta,
          } = wsEvent.data as {
            tool_id?: string | null;
            presentation_kind?: "draft" | "generic" | "platform" | null;
            ui_visibility?: ToolUIVisibilityStamp | null;
            args_delta?: unknown;
            index: number;
            tool_name?: string;
            tool_call_id?: string;
          };
          if (currentMessageIdRef.current && tool_name && tool_call_id) {
            streamingCallsRef.current.set(index, tool_call_id);
            const name = toolLookupName({ name: tool_name, tool_id, presentation_kind });
            if (isVisualTool(name) || (name === "publish_artifact" && !ui_visibility)) {
              visualCallsRef.current.add(tool_call_id);
              if (args_delta !== undefined) appendVisualArgs(tool_call_id, args_delta);
            }
            addToolCallPart(currentMessageIdRef.current, {
              id: tool_call_id,
              name: tool_name,
              tool_id,
              presentation_kind,
              ui_visibility,
              args: {},
              status: "pending",
            });
          }
          break;
        }

        // How far the arguments have streamed is not drawn: a byte count beside
        // the step said nothing a reader could use, and writing it into the store
        // on every frame re-rendered the turn hundreds of times a second. Drawings
        // and Apps are shown as they are written. Their arguments gather
        // outside the chat store (`visual-stream-store`).
        case "tool_call_delta": {
          const { index, args_delta } = wsEvent.data as { index: number; args_delta: unknown };
          const callId = streamingCallsRef.current.get(index);
          if (callId !== undefined && visualCallsRef.current.has(callId)) {
            appendVisualArgs(callId, args_delta);
          }
          break;
        }

        // A drawing's pictures, sent before it is rendered: its call is not in the
        // transcript until the turn ends, so the panel could not ask for them.
        case "visual_images": {
          const { tool_call_id, images } = wsEvent.data as {
            tool_call_id: string;
            images: Record<string, string>;
          };
          addVisualImages(tool_call_id, images);
          break;
        }

        case "text_delta": {
          // Append to the ordered parts timeline (extends the trailing
          // text part or starts a new one after a thinking/tool part).
          if (currentMessageIdRef.current) {
            const content = (wsEvent.data as { index: number; content: string }).content;
            appendTextDelta(currentMessageIdRef.current, content, newResponseRef.current);
            newResponseRef.current = false;
          }
          break;
        }

        case "thinking_delta": {
          // Reasoning trace from extended-thinking models - its own
          // ordered part so it renders before the tools/text that follow.
          if (!currentMessageIdRef.current) {
            createNewMessage("");
          }
          if (currentMessageIdRef.current) {
            const content = (wsEvent.data as { index: number; content: string }).content;
            appendThinkingDelta(currentMessageIdRef.current, content);
          }
          break;
        }

        case "tool_call": {
          const wire = wsEvent.data as {
            tool_name: string;
            tool_id?: string | null;
            presentation_kind?: "draft" | "generic" | "platform" | null;
            tool_call_id: string;
            run_id?: string;
          };
          const panel = activityPanel({ ...wire, name: wire.tool_name });
          const conversation =
            conversationApi.getState().currentConversationId ?? activeConversationId;
          const scope = workspaceActivityScope(
            activityOwner,
            activityActor,
            activityOrg,
            conversation,
            turnAgentIdRef.current ?? selectionApi.getState().selectedAgentId,
            workspaceTarget,
          );
          const activityId = JSON.stringify([scope, wire.tool_call_id]);
          if (panel) replayingWorkspaceCall.current = seenWorkspaceCalls.current.has(activityId);
          if (panel && !replayingWorkspaceCall.current) {
            seenWorkspaceCalls.current.add(activityId);
            setWorkspaceActivity({
              id: wire.tool_call_id,
              runId: wire.run_id,
              scope,
              panel,
              settled: false,
            });
          }
          if (currentMessageIdRef.current) {
            const { tool_name, args, tool_call_id, tool_id, presentation_kind, ui_visibility } =
              wsEvent.data as {
                tool_name: string;
                tool_id?: string | null;
                presentation_kind?: "draft" | "generic" | "platform" | null;
                ui_visibility?: ToolUIVisibilityStamp | null;
                args: Record<string, unknown>;
                tool_call_id: string;
              };
            const toolCall: ToolCall = {
              id: tool_call_id,
              name: tool_name,
              tool_id,
              presentation_kind,
              ui_visibility,
              args,
              status: "running",
            };
            if (visualCallsRef.current.delete(tool_call_id)) dropVisualArgs(tool_call_id);
            const holds = (message: ChatMessage) =>
              message.toolCalls?.some((call) => call.id === tool_call_id) === true;
            const { messages } = chatApi.getState();
            // The step `part_start` drew while the arguments streamed, when there
            // was one; or, for a call replayed after its approval, the segment that
            // asked for it, which a later question may have pushed up the thread.
            const owner =
              messages.find((m) => m.id === currentMessageIdRef.current && holds(m)) ??
              messages.find((m) => (m.conversationId ?? null) === activeConversationId && holds(m));
            const drawn = owner?.toolCalls?.find((call) => call.id === tool_call_id);
            if (owner && drawn) {
              updateToolCallPart(owner.id, tool_call_id, {
                ...toolCall,
                status:
                  drawn.status === "awaiting_answer" || drawn.status === "awaiting_approval"
                    ? drawn.status
                    : toolCall.status,
              });
            } else {
              addToolCallPart(currentMessageIdRef.current, toolCall);
            }
          }
          break;
        }

        case "tool_result": {
          const { tool_call_id, content, mcp_app } = wsEvent.data as {
            tool_call_id: string;
            content: string;
            mcp_app?: McpAppData;
          };
          setWorkspaceActivity((current) =>
            current?.id === tool_call_id && !current.settled
              ? { ...current, settled: true }
              : current,
          );
          // A resumed call belongs to the segment that requested approval,
          // which may precede the segment currently receiving model output.
          const owner = chatApi
            .getState()
            .messages.find(
              (message) =>
                (message.conversationId ?? null) === activeConversationId &&
                message.toolCalls?.some((call) => call.id === tool_call_id),
            );
          const messageId = owner?.id ?? currentMessageIdRef.current;
          if (messageId) {
            updateToolCallPart(messageId, tool_call_id, {
              result: content,
              status: "completed",
              ...(mcp_app ? { mcp_app } : {}),
            });
            const name = owner?.toolCalls?.find((call) => call.id === tool_call_id)?.name;
            const chosen = name ? localeChosenBy(name, content) : null;
            if (chosen) adoptAccountLocale(chosen);
            if (name) appearanceChosenBy(name, content);
            const saved = name ? contextSavedBy(name, content) : null;
            if (saved) adoptAccountContext(saved);
          }
          break;
        }

        case "final_result": {
          if (currentMessageIdRef.current) {
            const { output } = wsEvent.data as { output: string };
            updateMessage(currentMessageIdRef.current, (msg) => ({
              ...msg,
              // Keep the full ordered timeline for inspection, but copy only
              // the accepted output. A parked turn has no output yet.
              ...(output?.trim()
                ? {
                    content: output,
                    parts: settleText(msg.parts ?? [], output, "completed", msg.id),
                  }
                : {}),
              isStreaming: false,
            }));
          }
          // Don't clear currentMessageId yet - we need it for message_saved event
          currentGroupIdRef.current = null;
          break;
        }

        case "subagent_start":
        case "subagent_text_delta":
        case "subagent_thinking_delta":
        case "subagent_tool_call":
        case "subagent_tool_result":
        case "subagent_awaiting_approval":
        case "subagent_complete": {
          // One branch for every frame: the envelope's `type` is the frame's own
          // `kind` (see `AgentSession._subagent_event`), so the payload narrows
          // itself and the cases share one reducer instead of one copy each of
          // "find the task, change one field".
          if (wsEvent.type === "subagent_start") {
            delegationMessageIdRef.current = currentMessageIdRef.current;
          }
          setDelegations((current) => applyDelegationFrame(current, wsEvent.data as SubagentFrame));
          break;
        }

        case "browser_opened":
        case "browser_step":
        case "browser_frame":
        case "browser_finished":
        case "browser_held":
        case "browser_released":
        case "browser_needs_person":
        case "browser_control_error":
        case "browser_pointer": {
          // One branch for every frame: the envelope's `type` is the frame's own
          // `kind` (see `AgentSession._browser_event`), so the payload narrows
          // itself and the cases share one reducer.
          const frame = wsEvent.data as BrowserFrame;
          setBrowses((current) => applyBrowserFrame(current, frame));
          if (wsEvent.type === "browser_opened" && !replayingWorkspaceCall.current) {
            const opened = applyBrowserFrame([], frame)[0];
            if (opened?.navigable && !opened.environmentId && !opened.nativeId)
              setWorkspaceActivity((current) =>
                current?.panel === "browser"
                  ? { ...current, legacyBrowserCallId: opened.callId }
                  : current,
              );
          }
          break;
        }

        case "compaction_impossible": {
          // Not a state - a setting. The fixed overhead is already past the
          // trigger, so no summary can get under it and the platform refuses to
          // buy one on every request for ever. It does nothing, which on screen
          // is indistinguishable from a setting that works, so it says so.
          setCompactionImpossible(wsEvent.data as Compaction);
          break;
        }

        case "history_shelved": {
          // Earlier tool calls were set aside so the turn could carry on - because
          // a network filter refused the history, or because it passed its
          // threshold. Nothing to wait for, so a toast rather than the notice: the
          // agent can still read each call back when it needs one.
          const { reason, calls_shelved: count } = wsEvent.data as Compaction;
          toast.info(
            t(
              reason === "request_filtered"
                ? "historyShelved.filtered"
                : "historyShelved.threshold",
              {
                count: count ?? 0,
              },
            ),
          );
          break;
        }

        case "compaction_started":
        case "compaction_finished": {
          // Between two of the turn's own model requests, where nothing else
          // streams: summarising a long history is a whole request of its own, and
          // without this the chat stops dead for the length of it. Only the
          // summarising strategy sends these - the ones that edit a list and
          // return would be a spinner that appeared and vanished within a frame.
          setCompacting(
            wsEvent.type === "compaction_started" ? (wsEvent.data as Compaction) : null,
          );
          // A summary that ran is the answer to the warning above it.
          setCompactionImpossible(null);
          break;
        }

        case "sandbox_preparing": {
          setSandboxPreparing(true);
          break;
        }

        // Its own signal rather than the next tool result: a faster tool running
        // beside the sandbox one would clear the notice mid-build.
        case "sandbox_ready": {
          setSandboxPreparing(false);
          break;
        }

        case "personal_services_unavailable": {
          // Before the model answers, so the button that connects the account is on
          // screen while the agent is still saying it cannot reach it.
          setPersonalGaps((wsEvent.data as { services: PersonalServiceGap[] }).services);
          break;
        }

        case "skills_unavailable": {
          // The agent answers without them and was briefed to say so; this tells the person why.
          for (const skill of (wsEvent.data as { skills: UnavailableSkill[] }).skills) {
            toast.warning(
              skill.name === null
                ? t("skillsUnavailable.unnamed", { reason: skill.reason })
                : t("skillsUnavailable.named", { reason: skill.reason, name: skill.name }),
            );
          }
          break;
        }

        case "error": {
          const {
            message: said,
            code,
            budget,
          } = wsEvent.data as {
            message: string;
            code?: string;
            budget?: {
              scope: string;
              subject: string | null;
              spent_usd: string;
              limit_usd: string;
            };
          };
          if (code === "room_message_refused") {
            // A room's message, not a turn: back in the queue saying why, and
            // nothing a turn holds is touched.
            const { client_message_id: refusedId } = wsEvent.data as {
              client_message_id?: string | null;
            };
            const pending = refusedId ? roomPendingRef.current.get(refusedId) : undefined;
            if (!pending) break;
            roomPendingRef.current.delete(pending.message.id);
            // The queue on screen is the open room's: one refused elsewhere is
            // not put in it, where the drainer would send it to this room.
            if (pending.conversationId !== conversationApi.getState().currentConversationId) {
              if (pending.conversationId) {
                const previous = roomRefusals.current.get(pending.conversationId) ?? [];
                roomRefusals.current.set(pending.conversationId, [
                  { ...pending.message, refused: said },
                  ...previous,
                ]);
              }
              break;
            }
            chatApi.getState().removeMessage(pending.message.id);
            setQueue([{ ...pending.message, refused: said }, ...messageQueueRef.current]);
            break;
          }
          // A tool the agent hides only at run time is not in the agent list, so the
          // refusal is the one signal; the saved mode goes back to the agent's.
          const askAllRefused = code === ASK_ALL_NEEDS_CONFIGURATION;
          if (askAllRefused) {
            approvalModeRef.current = "follow_agent";
            useChatControlsStore
              .getState()
              .update(currentChatControlScope(), { approvalMode: "follow_agent" });
            void queryClient.invalidateQueries({ queryKey: qk.agents.all() });
          }
          // A filter in front of the model provider, not the provider: the stored
          // English sentence is for whoever runs the endpoint, this one for the reader.
          const message = askAllRefused
            ? t("controls.askAllLocked")
            : code === "request_filtered"
              ? t("requestFiltered")
              : budget
                ? t("budgetSpent", {
                    scope: budget.scope === "group" && budget.subject ? "department" : budget.scope,
                    department: budget.subject ?? "",
                    spent: money.format(budget.spent_usd, locale),
                    limit: money.format(budget.limit_usd, locale),
                  })
                : said;
          if (
            code !== "message_save_failed" &&
            followingRef.current === null &&
            stoppingRef.current?.kind === "socket" &&
            stoppingRef.current.answerRequestId === null
          )
            settleSocketStop(false);
          // This error may belong to a different followed turn. Only a terminal
          // marker for its own run can invalidate an already committed question.
          if (parkedQuestionRunRef.current === null) {
            setPendingQuestions(null);
            liveQuestionRef.current = false;
            runtimeQuestionIdRef.current = null;
          }
          setPendingConnection(null);
          setPendingComputerAccess(null);
          continueAfterComputerRef.current = null;
          computerRequestRef.current = null;
          // An open that failed ends the turn here, with no `complete` after it.
          setSandboxPreparing(false);
          awaitingConnectionRef.current = false;
          awaitingComputerRef.current = false;
          // A reply save failure means the prompt already ran, even if reconnecting
          // lost its acknowledgement. Offering Retry would execute it again.
          const refused = code === "message_save_failed" ? null : unconfirmedRef.current;
          unconfirmedRef.current = null;
          if (refused) {
            if (!refused.message.retryOf) chatApi.getState().removeMessage(refused.bubbleId);
            setQueue([
              { ...refused.message, refused: message || t("unknownError") },
              ...messageQueueRef.current,
            ]);
          }
          // A refusal before the turn opened a message - an agent with no model,
          // nobody picked to answer - lands in a message of its own under the
          // question it refused. Dropped, the question just sat there unanswered.
          // With no question waiting there is nothing to answer, and it stays out.
          // A queued message refused is back in the queue saying why, instead.
          const unanswered =
            !refused &&
            (retryingRef.current || chatApi.getState().messages.at(-1)?.role === "user");
          retryingRef.current = false;
          const id =
            (code === "message_save_failed" ? stoppedMessageIdRef.current : null) ??
            currentMessageIdRef.current ??
            (unanswered ? createNewMessage("") : null);
          if (id) {
            // A failure belongs to the run, not to the assistant's answer.
            updateMessage(id, (msg) => ({
              ...msg,
              isStreaming: false,
              runFailed: true,
              runOverBudget: budget !== undefined || undefined,
              runError: message || t("unknownError"),
            }));
            abandonOpenCalls(id);
          }
          if (followingRef.current === null) {
            setIsProcessing(false);
            setCompacting(null);
          }
          // The turn is over and no `subagent_complete` is coming for whatever was
          // still running. A panel left open past that spins forever - the state a
          // parked tool call used to sit in.
          // A lost transcript write does not stop background delegates.
          if (code !== "message_save_failed") setDelegations(closeOpenDelegations);
          break;
        }

        case "tool_approval_required": {
          // The run stopped on a gated tool call. The `approvals` queue has the
          // same rows and the email points at them; this is the shortcut for
          // whoever is already looking at the tab.
          const { action_requests, review_configs, run_id } = wsEvent.data as {
            action_requests: ActionRequest[];
            review_configs: ReviewConfig[];
            run_id: string;
          };
          if (terminalRunIdsRef.current.has(run_id)) break;
          const actionable = action_requests.filter(
            (request) => !decidedApprovalIdsRef.current.has(request.id),
          );
          if (actionable.length === 0) break;
          continueAfterComputerRef.current = null;
          // In a room everybody follows the turn, and the frame says what the person
          // who asked may do. Each reads their own from the run's parked calls
          // instead, once the steps below say what waits (#3902).
          if (!inRoomRef.current) {
            offeredApprovalBatchesRef.current.add(
              JSON.stringify([run_id, actionable.map((request) => request.tool_call_id).sort()]),
            );
            setPendingApproval({
              actionRequests: actionable,
              reviewConfigs: review_configs.filter((config) =>
                actionable.some((request) => request.tool_name === config.tool_name),
              ),
              runId: run_id,
              // Captured now, because `complete` follows this frame and clears it.
              messageId: currentMessageIdRef.current,
            });
          }
          // Resolve the cards rather than leaving them spinning. A parked call
          // produces no `tool_result` until somebody decides, so "running" is a
          // state it can sit in forever.
          if (currentMessageIdRef.current) {
            const id = currentMessageIdRef.current;
            for (const request of actionable) {
              updateToolCallPart(id, request.tool_call_id, { status: "awaiting_approval" });
            }
            // The only frame that names the run this turn is, and the turn that
            // parks is the only one that needs it: what somebody approves is
            // written as further segments of this run, and `MessageList` draws
            // them as one turn by matching exactly this id. A reloaded
            // conversation gets it from the stored message instead.
            updateMessage(id, (msg) => ({ ...msg, runId: run_id }));
          }
          break;
        }

        case "approval_decided": {
          // Somebody in the room answered an agent's waiting call: it stops waiting
          // for everybody at once, and says who answered (#3902).
          const data = wsEvent.data as {
            conversation_id: string;
            approval_id: string;
            run_id: string;
            status: RoomDecision["status"];
            decided_by: ChatPerson | null;
          };
          if (conversationApi.getState().currentConversationId !== data.conversation_id) break;
          decidedApprovalIdsRef.current.add(data.approval_id);
          setRoomDecisions((decisions) => ({
            ...decisions,
            [data.run_id]: {
              ...decisions[data.run_id],
              [data.approval_id]: { status: data.status, decidedBy: data.decided_by },
            },
          }));
          const unanswered = (current: PendingApproval | null | undefined) => {
            if (current?.runId !== data.run_id) return current;
            const left = current.actionRequests.filter((call) => call.id !== data.approval_id);
            return left.length === 0 ? null : { ...current, actionRequests: left };
          };
          setPendingApproval((current) => unanswered(current) ?? null);
          setRoomWaiting((waiting) => {
            const left = unanswered(waiting[data.run_id]);
            if (left === undefined) return waiting;
            if (left === null) {
              const { [data.run_id]: _answered, ...rest } = waiting;
              return rest;
            }
            return { ...waiting, [data.run_id]: left };
          });
          break;
        }

        case "computer_access": {
          // The agent reached for the person's files, and the run waits for them
          // to choose a folder or the whole computer.
          const wire = wsEvent.data as ComputerAccessRequest;
          const request = { ...wire, agent_id: wire.agent_id ?? turnAgentIdRef.current };
          computerRequestRef.current = request;
          setPendingComputerAccess(request);
          awaitingComputerRef.current = true;
          break;
        }

        case "connect_account": {
          // The agent reached for a service this person has not connected, and
          // the run is waiting on them - the only moment the card is worth its space.
          setPendingConnection(wsEvent.data as ConnectionRequest);
          awaitingConnectionRef.current = true;
          break;
        }

        case "steer_applied": {
          // The model has it: off the waiting list, and into the turn where it
          // landed - the text after it is the agent acting on it.
          const { text, said, sender } = wsEvent.data as {
            text: string;
            /** Somebody else's words in a room, where `text` is what the agent read. */
            said?: string;
            sender?: ChatPerson;
          };
          setSteers((waiting) => {
            const index = waiting.findIndex((steer) => steer.text === text);
            return index < 0 ? waiting : [...waiting.slice(0, index), ...waiting.slice(index + 1)];
          });
          if (currentMessageIdRef.current) {
            updateMessage(currentMessageIdRef.current, (msg) => ({
              ...msg,
              parts: [
                ...(msg.parts ?? []),
                { id: clientId(), type: "steer", content: said ?? text, steeredBy: { sender } },
              ],
            }));
          }
          break;
        }

        case "steer_unapplied": {
          // Too late for the turn it was sent into: sent as the next message
          // instead, through the queue that already does exactly that.
          const { texts } = wsEvent.data as { texts: string[] };
          setSteers((waiting) => waiting.filter((steer) => !texts.includes(steer.text)));
          setQueue([
            ...messageQueueRef.current,
            ...texts.map((text) => ({ id: clientId(), content: text })),
          ]);
          break;
        }

        case "run_answer_result": {
          const result = wsEvent.data as RunAnswerResult;
          const pending = pendingRunAnswerRef.current;
          if (pending === null || pending.requestId !== result.request_id) break;
          pendingRunAnswerRef.current = null;
          if (
            stoppingRef.current?.kind === "socket" &&
            stoppingRef.current.answerRequestId === result.request_id
          ) {
            const confirmed =
              "error" in result &&
              result.error.details?.run_id === pending.runId &&
              result.error.details.status === "cancelled";
            settleSocketStop(confirmed);
            if (confirmed) {
              terminalRunIdsRef.current.add(pending.runId);
              const reply = chatApi
                .getState()
                .messages.findLast(
                  (message) => message.role === "assistant" && message.runId === pending.runId,
                );
              if (reply) {
                updateMessage(reply.id, (message) => ({
                  ...message,
                  isStreaming: false,
                  wasStopped: true,
                }));
                abandonOpenCalls(reply.id);
              }
              pending.reject(new RunAnswerInterrupted());
              onTurnInterrupted?.();
              break;
            }
          }
          if ("result" in result) pending.resolve(result.result);
          else {
            const body = { error: result.error };
            pending.reject(new ApiError(result.error.status, parseErrorMessage(body), body));
          }
          break;
        }

        case "user_question_required": {
          const { run_id, questions } = wsEvent.data as {
            run_id: string;
            questions: ParkedQuestion[];
          };
          if (
            terminalRunIdsRef.current.has(run_id) ||
            stopConfirmedRef.current ||
            answeringQuestionRef.current !== null ||
            questions.length === 0
          )
            break;
          const messages = chatApi.getState().messages;
          const message =
            messages.find((message) => message.id === currentMessageIdRef.current) ??
            [...messages].reverse().find((message) => message.runId === run_id);
          const conversation =
            conversationApi.getState().currentConversationId ?? activeConversationId;
          const callIds = new Set(questions.map((question) => question.tool_call_id));
          const calls = message?.toolCalls ?? [];
          const matches = calls.some((call) => callIds.has(call.id));
          // A delayed frame may belong to a turn that was left, or to an earlier
          // run in this conversation. Only the matching message may offer it.
          if (
            !message ||
            (message.conversationId && message.conversationId !== conversation) ||
            (message.runId !== run_id && !matches) ||
            (calls.length > 0 && !matches)
          )
            break;
          if (
            calls.some(
              (call) => callIds.has(call.id) && ["completed", "error"].includes(call.status),
            )
          )
            break;
          updateMessage(message.id, (message) => ({
            ...message,
            runId: run_id,
            runWaitingFor: "answer",
          }));
          for (const call of calls) {
            if (callIds.has(call.id))
              updateToolCallPart(message.id, call.id, { status: "awaiting_answer" });
          }
          offerParkedQuestion(questions, run_id, message.id);
          break;
        }

        case "runtime_question_closed": {
          const data: unknown = wsEvent.data;
          if (
            !data ||
            typeof data !== "object" ||
            !("runtime_question_id" in data) ||
            typeof data.runtime_question_id !== "string" ||
            data.runtime_question_id !== runtimeQuestionIdRef.current
          )
            break;
          runtimeQuestionIdRef.current = null;
          liveQuestionRef.current = false;
          liveQuestionSubmission.current = null;
          setSubmittingQuestions(false);
          setPendingQuestions(null);
          break;
        }

        case "ask_user": {
          liveQuestionRef.current = true;
          liveQuestionBatchId.current = clientId();
          liveQuestionSubmission.current = null;
          setSubmittingQuestions(false);
          const { questions, runtime_question_id } = wsEvent.data as {
            questions: WireQuestion[];
            runtime_question_id?: unknown;
          };
          runtimeQuestionIdRef.current =
            typeof runtime_question_id === "string" && runtime_question_id.length <= 128
              ? runtime_question_id
              : null;
          setPendingQuestions(
            toAskUserQuestions(questions ?? [], runtimeQuestionIdRef.current ?? undefined),
          );
          const messageId = currentMessageIdRef.current;
          const message = chatApi.getState().messages.find((message) => message.id === messageId);
          setLiveQuestionTarget({
            id: liveQuestionBatchId.current,
            messageId,
            toolCallIds: (message?.toolCalls ?? [])
              .filter(
                (call) =>
                  toolLookupName(call) === "ask_user_question" &&
                  ["running", "awaiting_answer"].includes(call.status),
              )
              .map((call) => call.id),
          });
          for (const call of message?.toolCalls ?? []) {
            if (
              toolLookupName(call) === "ask_user_question" &&
              call.status === "running" &&
              messageId
            ) {
              updateToolCallPart(messageId, call.id, { status: "awaiting_answer" });
            }
          }
          break;
        }

        case "ask_user_answered": {
          const { request_id, asked_by } = wsEvent.data as {
            request_id?: unknown;
            asked_by?: unknown;
          };
          const submitted = liveQuestionSubmission.current;
          if (!submitted || submitted.requestId !== request_id) break;
          liveQuestionSubmission.current = null;
          setPendingQuestions(null);
          setSubmittingQuestions(false);
          const message = chatApi
            .getState()
            .messages.find(
              (message) =>
                message.id === submitted.messageId || message.renderKey === submitted.messageId,
            );
          if (!message) break;
          const questionCalls = (message.toolCalls ?? []).filter(
            (call) =>
              submitted.toolCallIds.includes(call.id) &&
              toolLookupName(call) === "ask_user_question",
          );
          if (questionCalls.length > 0) {
            for (const call of questionCalls)
              updateToolCallPart(message.id, call.id, {
                status: "completed",
                result: retainQuestionAnswerResult(
                  { questions: submitted.questions },
                  questionAnswerResult(submitted.questions, submitted.answers),
                  call.result ?? "{}",
                ),
              });
          } else {
            updateMessage(message.id, (message) => ({
              ...message,
              parts: [
                ...(message.parts ?? []),
                ...submitted.questions.map((question, index) => {
                  const answer = submitted.answers[index];
                  return {
                    id: index === 0 ? submitted.requestId : `${submitted.requestId}:${index}`,
                    type: "ask_user" as const,
                    question: question.question,
                    answer:
                      !answer || answer.skipped
                        ? "(skipped)"
                        : answer.selected?.join(", ") || answer.answer,
                    askedBy: typeof asked_by === "string" ? asked_by : undefined,
                  };
                }),
              ],
            }));
          }
          break;
        }

        case "session_ready": {
          settleSocketStop(false);
          stoppedMessageIdRef.current = null;
          stopConfirmedRef.current = false;
          sessionReadyRef.current = true;
          setSessionReady(true);
          break;
        }

        case "complete": {
          retryingRef.current = false;
          const { conversation_id, run_id, stopped, usage } = wsEvent.data as {
            conversation_id?: string | null;
            run_id?: string | null;
            stopped?: boolean;
            usage?: TurnUsage | null;
          };
          if (
            inRoomRef.current &&
            conversation_id &&
            conversation_id === conversationApi.getState().currentConversationId
          )
            onRoomMessageHeardRef.current?.(conversation_id);
          const pending = stoppingRef.current;
          if (pending?.kind === "socket" && pending.answerRequestId === null) {
            // The socket serializes its own turns. A frame from a different
            // conversation cannot settle this request.
            const conversation = pending.conversationId ?? activeConversationId;
            if (
              followingRef.current !== null ||
              (conversation_id && conversation !== null && conversation_id !== conversation)
            )
              break;
            settleSocketStop(stopped === true);
          }
          if (stopped) {
            pauseQueued();
            if (
              followingRef.current === null &&
              (pending === null || (pending.kind === "socket" && pending.answerRequestId === null))
            ) {
              stopConfirmedRef.current = true;
              stoppedMessageIdRef.current = currentMessageIdRef.current;
              if (stoppedMessageIdRef.current)
                updateMessage(stoppedMessageIdRef.current, (message) => ({
                  ...message,
                  wasStopped: true,
                }));
              if (liveQuestionRef.current) {
                liveQuestionRef.current = false;
                runtimeQuestionIdRef.current = null;
                setPendingQuestions(null);
              }
            }
          }
          if (
            continueAfterComputerRef.current &&
            !stopped &&
            !stopConfirmedRef.current &&
            followingRef.current === null
          ) {
            setQueue([
              ...messageQueueRef.current,
              {
                id: clientId(),
                content: t("localAccess.continue"),
                agentId: continueAfterComputerRef.current.agentId,
              },
            ]);
          }
          if (followingRef.current === null) {
            const finished =
              conversation_id ??
              conversationApi.getState().currentConversationId ??
              activeConversationId;
            const completedMessage = chatApi
              .getState()
              .messages.find(
                (message) =>
                  message.id === (currentMessageIdRef.current ?? stoppedMessageIdRef.current),
              );
            const parked = completedMessage?.toolCalls?.some(
              (call) => call.status === "awaiting_approval" || call.status === "awaiting_answer",
            );
            if (
              finished &&
              (run_id ||
                stopConfirmedRef.current ||
                (run_id === undefined && completedMessage && !parked))
            )
              useWorkingStore.getState().finish(finished, run_id ?? completedMessage?.runId);
            processingRef.current = false;
            setIsProcessing(false);
            refreshStartAfterTurn(queryClient);
          } else if (run_id && conversation_id === followingRef.current) {
            useWorkingStore.getState().finish(conversation_id, run_id);
          }
          // A connection prompt belongs to the live turn. Durable approval and
          // question cards outlive this socket's turn and resume their own runs.
          setPendingConnection(null);
          setPendingComputerAccess(null);
          continueAfterComputerRef.current = null;
          computerRequestRef.current = null;
          awaitingConnectionRef.current = false;
          awaitingComputerRef.current = false;
          // Absent is left absent, rather than clearing a number the previous
          // turn legitimately reported: the strip would flicker to nothing.
          {
            // **`complete` is not the cue to tear a delegation down.** It says the
            // *parent* is finished, and a background delegation reports after that -
            // so the panels are left exactly as they are and each closes on its own
            // `subagent_complete`. The one exception is the cancelled path, which
            // sends `stopped` (`AgentSession._run_turn`): nothing more is coming for
            // a run that was cancelled, so whatever was open is closed here. Until
            // now the frontend never read this field at all.
            if (stopped) setDelegations(closeOpenDelegations);
            if (currentMessageIdRef.current) {
              abandonOpenCalls(currentMessageIdRef.current);
            }
            // Whatever else this turn did, it is not summarising any more.
            setCompacting(null);
            setSandboxPreparing(false);
            if (usage) {
              setLiveUsage({
                // From the store rather than the render closure: a turn that created
                // the conversation learns its id from `conversation_created` in this
                // same handler, and the closure still holds `null`.
                conversationId:
                  conversationApi.getState().currentConversationId ?? activeConversationId,
                usage,
              });
              // Also on the message itself. The strip under the input only ever
              // describes the last turn, so in a long conversation there is no
              // way to see which answer was the expensive one - and "the one
              // that read four documents" is exactly the question somebody
              // watching a budget is asking.
              if (currentMessageIdRef.current)
                updateMessage(currentMessageIdRef.current, (msg) => ({ ...msg, usage }));
              // And the thread's running total, which was read when the
              // transcript loaded and is a conversation out of date by the
              // second message.
              void refreshConversationCost();
            }
          }
          // A terminal frame may arrive without final_result, including a stop.
          if (currentMessageIdRef.current)
            updateMessage(currentMessageIdRef.current, (message) => ({
              ...message,
              isStreaming: false,
            }));
          setCurrentMessageId(null);
          // The turn just debited credits server-side - nudge any mounted
          // billing view to refetch so the user doesn't see stale numbers.
          if (typeof window !== "undefined") {
            window.dispatchEvent(new Event("billing:refresh"));
          }
          break;
        }
      }
    },
    [
      chatApi,
      conversationApi,
      forgetWaiting,
      selectionApi,
      activityOwner,
      activityActor,
      activityOrg,
      workspaceTarget,
      scoped,
      // currentMessageId is read via currentMessageIdRef inside the handler,
      // so we deliberately omit it here - that's the whole point of the ref.
      addMessage,
      updateMessage,
      appendTextDelta,
      appendThinkingDelta,
      addToolCallPart,
      updateToolCallPart,
      rewindMessage,
      abandonOpenCalls,
      offerParkedQuestion,
      adoptCreatedConversation,
      setCurrentConversationId,
      setCurrentMessageId,
      onConversationCreated,
      onConversationListable,
      onTurnSaved,
      onTurnInterrupted,
      settleAttachedStop,
      setFollowing,
      activeConversationId,
      refreshConversationCost,
      setQueue,
      persistQueue,
      pauseQueued,
      settleSocketStop,
      queryClient,
      t,
      locale,
      money,
    ],
  );

  // Whether there is an access token, not which one it is.
  //
  // It lives in memory only (populated by login/refresh responses) and is sent
  // to the WS via Sec-WebSocket-Protocol rather than a URL query string, so it
  // does not end up in access logs or Referer headers. The socket authenticates
  // with the token it shook hands with and the server never re-checks it, so
  // the *value* is not this hook's business - and subscribing to it made it so.
  // `ensureTokenRefresh` mints a new one about every twenty minutes per open tab
  // (it polls every ten, and the BFF's access cookie expires after fifteen, so
  // every second poll refreshes), and each new value closed the socket a turn
  // was streaming on: the server read the close as the reader leaving, cancelled
  // the run, and the `complete` frame that would have ended the turn on screen
  // went to the socket that had just gone. Turns run for minutes here, so a
  // large share of them were caught.
  //
  // A boolean, so this re-renders when a token appears or goes away - a login, a
  // logout - and not when one is replaced.
  const hasAccessToken = useAuthStore((state) => state.accessToken !== null);

  // The active org travels in the query string because a browser cannot set
  // headers on a WebSocket handshake (the HTTP API uses X-Organization-Id).
  // An org id is not a secret - the server verifies membership and closes the
  // socket otherwise. Switching orgs changes the URL, which reconnects the
  // socket, so a conversation never continues under the wrong organization.
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const tenantId = useTenantId();
  const queueAccountId = useAuthStore((state) => state.user?.id);
  useLayoutEffect(() => {
    pendingNextSteps.current.clear();
    stoppedMessageIdRef.current = null;
    stopConfirmedRef.current = false;
  }, [queueAccountId, tenantId, activeOrgId]);
  const { wsUrl: wsOrigin } = usePublicConfig();
  const wsUrl = useMemo(() => {
    const base = `${wsOrigin}/api/v1/ws/agent`;
    return activeOrgId ? `${base}?organization_id=${encodeURIComponent(activeOrgId)}` : base;
  }, [wsOrigin, activeOrgId]);
  // Read from the store when a socket is actually opened, so a reconnect
  // authenticates with the freshest token without a refresh being able to
  // provoke one. Stable, so `connect` keeps its identity.
  const wsProtocols = useCallback(() => {
    const token = useAuthStore.getState().accessToken;
    return token ? [`access_token.${token}`, "chat"] : undefined;
  }, []);

  // Guards against firing a token refresh on every backoff attempt - one
  // in-flight /me at a time is enough to recover a stale access token.
  const refreshingRef = useRef(false);

  const handleWebSocketBatch = useCallback(
    (events: readonly MessageEvent[]) => {
      for (const event of coalesceChatFrames(events)) handleWebSocketMessage(event);
    },
    [handleWebSocketMessage],
  );

  /**
   * After a dropped connection, settle the room messages it took but never
   * echoed, in the room open now; the others wait for theirs to be opened. The
   * same client id makes a resend safe. First reconcile the optimistic bubble
   * with the saved transcript. A transient lookup failure gets one more read.
   */
  const settleStrandedRoomPosts = useCallback(async () => {
    const conversation = conversationApi.getState().currentConversationId;
    const stranded = [...roomPendingRef.current.values()].filter(
      (post) =>
        post.stranded && post.conversationId === conversation && !roomLookups.current.has(post),
    );
    if (!conversation || stranded.length === 0) return;
    for (const post of stranded) roomLookups.current.add(post);
    const lookup = () =>
      savedRoomPosts(
        conversation,
        stranded.map((post) => post.message.id),
        Math.min(...stranded.map((post) => post.sentAt)),
      );
    let saved: Map<string, string> | null;
    try {
      saved = await lookup();
    } catch (error) {
      if (
        conversationApi.getState().currentConversationId !== conversation ||
        !stranded.some((post) => roomPendingRef.current.get(post.message.id) === post)
      )
        return;
      saved =
        error instanceof ApiError && error.status < 500 ? null : await lookup().catch(() => null);
    } finally {
      for (const post of stranded) roomLookups.current.delete(post);
    }
    if (conversationApi.getState().currentConversationId !== conversation) return;
    const lost: QueuedMessage[] = [];
    for (const post of stranded) {
      // Its echo came in while the lookup was out.
      if (roomPendingRef.current.get(post.message.id) !== post) continue;
      roomPendingRef.current.delete(post.message.id);
      const savedId = saved?.get(post.message.id);
      if (savedId === undefined) {
        chatApi.getState().removeMessage(post.message.id);
        // An unavailable or truncated transcript proves neither delivery nor loss.
        lost.push(saved === null ? { ...post.message, roomUnconfirmed: true } : post.message);
        continue;
      }
      updateMessage(post.message.id, (message) => ({
        ...message,
        id: savedId,
        isTemporaryId: false,
        renderKey: message.renderKey ?? message.id,
      }));
    }
    if (lost.length > 0) setQueue([...lost, ...messageQueueRef.current]);
    else persistQueue();
  }, [chatApi, conversationApi, persistQueue, setQueue, updateMessage]);

  const { isConnected, connect, disconnect, reopen, sendMessage } = useWebSocket({
    url: wsUrl,
    onOpen: () => {
      void settleStrandedRoomPosts();
      // Another member can decide while this socket is away. Re-read the
      // current batch even when its tool ids have not changed.
      if (inRoomRef.current) {
        parkedApprovalReadsRef.current.clear();
        offeredApprovalBatchesRef.current.clear();
        setRoomReconnect((generation) => generation + 1);
      }
    },
    protocols: wsProtocols,
    onMessage: handleWebSocketMessage,
    onMessageBatch: handleWebSocketBatch,
    messageScope: JSON.stringify([activeOrgId, queueAccountId, activeConversationId]),
    identity: queueAccountId,
    // A dropped socket is often a stale access token. Refresh it so the
    // auto-reconnect (and the token-gated connect effect) uses a fresh one.
    // The hook only calls this on genuine drops (not deliberate disconnects),
    // and the ref keeps concurrent reconnect attempts from stampeding /me.
    // Through `apiClient`, whose /auth/me runs under the cross-tab auth lock:
    // this read can spend the refresh cookie too, and several tabs' sockets
    // dropping together would otherwise rotate it more than once.
    onClose: () => {
      settleSocketStop(false);
      setTyping([]);
      // Whether the room saved these is now known only to the room.
      for (const post of roomPendingRef.current.values()) post.stranded = true;
      if (refreshingRef.current) return;
      refreshingRef.current = true;
      void (async () => {
        try {
          // Through `apiClient`, not a bare fetch: `/auth/me` refreshes on the
          // server when the access cookie has expired, and only `apiClient` sends
          // it under the cross-tab auth lock. An expired access token closes this
          // socket at the same moment the page's own requests start refreshing,
          // and the unserialized refresh here was one of that burst.
          const data = await apiClient.get<{ access_token?: string }>("/auth/me");
          if (data?.access_token) useAuthStore.getState().setAccessToken(data.access_token);
        } catch {
          // ignore - backoff reconnect will retry
        } finally {
          refreshingRef.current = false;
        }
      })();
    },
  });

  // Own the socket lifecycle here: only open once the in-memory access token is
  // available (the WS authenticates via Sec-WebSocket-Protocol). Connecting
  // before the token loads used to open a token-less socket that the server
  // rejects, triggering a reconnect storm + console errors on every page load.
  //
  // Gated on whether there is a token, not on which one it is: a refresh landing
  // mid-answer used to run this cleanup and take the turn with it. A genuine
  // drop still reconnects through the hook's own backoff, and reads the newest
  // token when it does.
  useEffect(() => {
    if (!hasAccessToken) return;
    connect();
    return () => disconnect();
  }, [hasAccessToken, connect, disconnect]);

  /** Send one message as a turn; answers the id of its bubble on the transcript. */
  /**
   * Send a person's message to the room: drawn at once as theirs, settled when
   * the room hands it back saved, and back in the queue saying why if refused.
   * None of a turn's state is touched - nobody answers it.
   */
  const sendInRoom = useCallback(
    (
      content: string,
      mentions?: Mentionable[],
      thread?: RoomThread,
      id: string = clientId(),
      fileIds?: string[],
      files?: ChatMessageFile[],
      savedReply?: MessageReply | null,
    ): string => {
      const replyTo =
        savedReply !== undefined ? savedReply : (thread?.root ?? chatApi.getState().replyTo);
      const excerpt = quotedExcerpt(replyTo);
      const delivered = sendMessage({
        type: "room_message",
        ...(fileIds?.length ? { file_ids: fileIds } : {}),
        conversation_id: conversationId,
        message: content,
        client_message_id: id,
        ...(replyTo ? { reply_to: answeredId(replyTo) } : {}),
        ...(excerpt === undefined ? {} : { quoted_excerpt: excerpt }),
        // A room is reached by joining it: naming somebody never shares it.
        ...(mentions?.length
          ? { mentions: mentions.map((mention) => ({ kind: mention.kind, id: mention.id })) }
          : {}),
      });
      // A socket already closing takes nothing: the message goes back to the
      // head of the queue, which sends it once the connection is back.
      if (!delivered) {
        setQueue([
          {
            id,
            content,
            mentions,
            ...(thread ? { thread } : {}),
            ...(fileIds?.length ? { fileIds, files } : {}),
            ...(replyTo ? { replyTo } : {}),
          },
          ...messageQueueRef.current,
        ]);
        return id;
      }
      if (savedReply === undefined) chatApi.getState().setReplyTo(null);
      const author = useAuthStore.getState().user;
      addMessage({
        id,
        clientMessageId: id,
        sender: author
          ? {
              user_id: author.id,
              name: author.full_name || author.email,
              has_avatar: !!author.avatar_url,
              avatar_color: author.avatar_color ?? null,
            }
          : undefined,
        role: "user",
        content,
        timestamp: new Date(),
        conversationId: conversationId || undefined,
        isTemporaryId: true,
        replyTo: replyTo ?? undefined,
        mentions,
        files,
        fileIds,
      });
      roomPendingRef.current.set(id, {
        message: {
          id,
          content,
          mentions,
          ...(thread ? { thread } : {}),
          ...(fileIds?.length ? { fileIds, files } : {}),
          ...(replyTo ? { replyTo } : {}),
        },
        conversationId: conversationId ?? null,
        sentAt: Date.now(),
        stranded: false,
      });
      persistQueue();
      return id;
    },
    [chatApi, addMessage, sendMessage, conversationId, persistQueue, setQueue],
  );

  const doSend = useCallback(
    (
      content: string,
      fileIds?: string[],
      files?: ChatMessageFile[],
      mentions?: Mentionable[],
      agentOverride?: string | null,
      retryOf?: string,
      thread?: RoomThread,
      queuedId?: string,
      savedReply?: MessageReply | null,
    ): string => {
      const roomAgent = inRoomRef.current ? askedAgent(mentions, thread) : undefined;
      if (inRoomRef.current && !retryOf && roomAgent === undefined)
        return sendInRoom(content, mentions, thread, queuedId, fileIds, files, savedReply);
      retryingRef.current = retryOf !== undefined;
      stoppedMessageIdRef.current = null;
      resumedRunIdRef.current = undefined;
      stopConfirmedRef.current = false;
      unconfirmedRef.current = null;
      sessionReadyRef.current = false;
      setSessionReady(false);
      // The previous turn's panels belong to the previous turn. Cleared here rather
      // than on `complete` so they survive it - which is the whole point - and a
      // late frame from a background delegation of the turn before is dropped by
      // `applyDelegationFrame` rather than opening a nameless panel.
      setDelegations([]);
      // Keep the last browser previews and local desktop available across follow-up turns.
      setBrowses(retainedChatBrowses);
      setPersonalGaps([]);
      // Asking something new is the reader deciding not to wait for the turn
      // whose socket went away. Their call to make, and it is the only other
      // thing that releases the queue.
      //
      // The consequence used to be stated nowhere: the lost turn runs on under
      // its old session for up to the detached grace, so this question loads a
      // history without its answer, and that answer lands in the transcript
      // after this one was asked. The notice does not go away, it changes what
      // it says - the reader is told which answer is still coming rather than
      // finding it later in the wrong place.
      const waiting = interruptedForRef.current;
      if (waiting !== null) {
        interruptedForRef.current = null;
        setInterruptedFor(null);
        setDetachedThreads((threads) => new Set(threads).add(waiting.id));
      }
      // A new question ends whatever the agent was saying, and it is the only
      // boundary that always holds. `complete` clears this on every ordinary
      // ending, but a socket that dropped mid-answer sends no `complete` at all -
      // and now that a turn is one message rather than one per model request, a
      // ref still pointing at the abandoned turn would have the next answer
      // appended to it. The half-written one also stops rendering its cursor,
      // which nothing else was going to do for it.
      if (currentMessageIdRef.current) {
        updateMessage(currentMessageIdRef.current, (msg) => ({ ...msg, isStreaming: false }));
        setCurrentMessageId(null);
      }
      const userMessageId = retryOf ?? clientId();
      currentUserMessageIdRef.current = retryOf ? null : userMessageId;
      // A queued or regenerated turn keeps the quote chosen when it was submitted.
      // A later composer selection belongs to the next message, not this one.
      const replyTo =
        savedReply !== undefined
          ? savedReply
          : retryOf
            ? (thread?.root ?? null)
            : (thread?.root ?? chatApi.getState().replyTo);
      if (!retryOf && savedReply === undefined) chatApi.getState().setReplyTo(null);
      // A question asked outside a thread is answered under itself.
      turnThreadRef.current = inRoomRef.current ? (replyTo ?? questionReply(userMessageId)) : null;
      const author = useAuthStore.getState().user;
      if (!retryOf)
        addMessage({
          id: userMessageId,
          clientMessageId: userMessageId,
          sender: author
            ? {
                user_id: author.id,
                name: author.full_name || author.email,
                has_avatar: !!author.avatar_url,
                avatar_color: author.avatar_color ?? null,
              }
            : undefined,
          role: "user",
          content,
          timestamp: new Date(),
          conversationId: conversationId || undefined,
          fileIds,
          files,
          // Its id is this tab's until a reload reads the stored one, so nothing
          // may be addressed to it yet - a reply to it included.
          isTemporaryId: true,
          replyTo: replyTo ?? undefined,
          mentions,
        });
      setIsProcessing(true);
      // Now, not after the render: the turn's first frame may come before it.
      processingRef.current = true;
      const payload: Record<string, unknown> = {
        message: content,
        allow_setup_reply: true,
        ...(retryOf ? { retry_of: retryOf } : { client_message_id: userMessageId }),
        conversation_id: conversationId || null,
      };
      if (fileIds?.length) payload.file_ids = fileIds;
      if (replyTo) payload.reply_to = answeredId(replyTo);
      const excerpt = quotedExcerpt(replyTo);
      if (excerpt !== undefined) payload.quoted_excerpt = excerpt;
      // Only on the turn that starts the conversation: the server files a new
      // chat into the project and ignores the field on every turn after.
      const projectId = conversationApi.getState().pendingProjectId;
      if (!conversationId && projectId) payload.project_id = projectId;
      // Resolved again on the server as the person, against what the agent reaches.
      if (mentions?.length) {
        payload.mentions = mentions.map((mention) => ({
          kind: mention.kind,
          id: mention.id,
          // A room is reached by joining it: naming somebody there never shares it.
          ...(mention.share && !inRoomRef.current ? { share: mention.share } : {}),
        }));
      }
      // A model profile from the vault - the agent runs on it for this turn
      // instead of the model its spec names, and the run records which.
      // Neither control is on screen in a room, so neither is sent from one.
      if (modelProfileRef.current && !inRoomRef.current)
        payload.model_profile_id = modelProfileRef.current;
      // How much this session wants to be asked before a gated tool runs. Sent
      // only when it is not the default, so a client that never touched the
      // control sends nothing and the server follows the agent - and refused
      // rather than downgraded if this caller may not waive (#925).
      if (approvalModeRef.current !== "follow_agent" && !inRoomRef.current) {
        payload.approval_mode = approvalModeRef.current;
      }
      // "Work on: This computer" (#2305): the folder and mode, read at send
      // time like the agent. The desktop app checks both against what the person
      // granted on that computer, whatever this frame says.
      // Resolve before the first frame as well: sending may beat the project
      // chip's metadata fetch. applyProject preserves an explicit draft override.
      if (!conversationId && projectId && isDesktopShell(readShellInfo())) {
        const key = projectFolderKey(useAuthStore.getState().user?.id ?? null, tenantId, projectId);
        if (key !== null) {
          useWorkOnStore
            .getState()
            .applyProject(key, useProjectFoldersStore.getState().byProject[key] ?? null);
        }
      }
      const local = useWorkOnStore.getState().targetFor(conversationId || null);
      const execution = useWorkOnStore.getState().executionFor(conversationId || null, projectId);
      // Local folder consent has its own executor; a remembered cloud selection
      // is used again only when the person returns to the cloud.
      if (!scoped && execution !== null && local === null)
        payload.project_execution_target = execution;
      const localBrowser = useWorkOnStore.getState().browserFor(conversationId || null);
      const localComputer = useWorkOnStore.getState().computerFor(conversationId || null);
      const localCoding = useWorkOnStore.getState().codingFor(conversationId || null);
      const codingPreferences = useWorkOnStore
        .getState()
        .codingPreferencesFor(conversationId || null);
      // Chosen per chat and never inherited, so it is read here and not from the target.
      const localSkills = useWorkOnStore.getState().skillsFor(conversationId || null);
      const target: Record<string, unknown> | null = local
        ? {
            ...local,
            ...(localComputer || local.computer !== undefined ? { computer: localComputer } : {}),
            ...(localBrowser || local.browser !== undefined ? { browser: localBrowser } : {}),
          }
        : localBrowser || localComputer || localCoding || localSkills.length > 0
          ? {
              ...(localBrowser ? { browser: true } : {}),
              ...(localComputer ? { computer: true } : {}),
            }
          : null;
      if (target && !inRoomRef.current)
        payload.local = {
          ...target,
          ...(localSkills.length > 0 ? { skills: localSkills } : {}),
          ...(localCoding
            ? {
                coding_agent: localCoding,
                coding_model: codingPreferences.model,
                coding_effort: codingPreferences.effort,
              }
            : {}),
        };
      if (pageRef.current) payload.page = { path: pageRef.current };
      const test = testingRef.current;
      if (test) {
        payload.test = true;
        if (test.draft) payload.draft = true;
        else if (test.environmentId) payload.environment_id = test.environmentId;
      }
      // Ordinary queued messages follow the picker at send time, including the
      // trusted setup-only starter. Computer access continuations stay with the
      // agent that requested access; the server checks execution or setup access.
      const agentId =
        roomAgent ??
        (agentOverride === undefined ? selectionApi.getState().selectedAgentId : agentOverride);
      if (agentId) payload.agent_id = agentId;
      // The room routes by participant. A retry addresses only the agent
      // that failed, even when the original question named several of them.
      if (inRoomRef.current && retryOf && agentId) {
        payload.mentions = [
          { kind: "participant", id: agentId },
          ...(mentions ?? [])
            .filter((item) => item.kind !== "participant")
            .map(({ kind, id }) => ({ kind, id })),
        ];
      }
      turnAgentIdRef.current = agentId;
      pendingFileRootRef.current =
        local && !local.computer_grant
          ? {
              root: local.folder,
              account: useAuthStore.getState().user?.id ?? null,
              organization: useOrgStore.getState().activeOrgId,
            }
          : null;
      sendMessage(payload);
      return userMessageId;
    },
    [
      selectionApi,
      conversationApi,
      chatApi,
      addMessage,
      updateMessage,
      setCurrentMessageId,
      sendMessage,
      sendInRoom,
      conversationId,
      // The store action that shuts the browse panel when this turn ends the
      // previous one's browse. Stable, and listed rather than omitted.
      tenantId,
      scoped,
    ],
  );

  const sendChatMessage = useCallback(
    (
      content: string,
      fileIds?: string[],
      files?: ChatMessageFile[],
      mentions?: Mentionable[],
      retryOf?: string,
      thread?: RoomThread,
      replyTo?: MessageReply | null,
    ) => {
      // A repeated click while this retry is running must not enqueue another run.
      if (
        retryOf &&
        (retryingRef.current || messageQueueRef.current.some((entry) => entry.retryOf === retryOf))
      )
        return;
      // A thread follows its own replies. Preserve the reader's place in
      // the main room when sending from the side panel.
      const pendingReply =
        replyTo !== undefined ? replyTo : (thread?.root ?? chatApi.getState().replyTo);
      const followMain = !inRoomRef.current || !(thread || pendingReply);
      // People can pass an agent wait, but never a held message or a post
      // already waiting for the queue timer, even just after a manual retry.
      const waitForRoomQueue =
        inRoomRef.current &&
        messageQueueRef.current.some(
          (message) => message.paused || deliveryHeld(message) || humanRoomPost(message),
        );
      if (
        inRoomRef.current &&
        !waitForRoomQueue &&
        !retryOf &&
        askedAgent(mentions, thread) === undefined &&
        isConnected
      ) {
        const sentId = sendInRoom(
          content,
          mentions,
          thread,
          undefined,
          fileIds,
          files,
          replyTo !== undefined ? replyTo : undefined,
        );
        if (followMain) setSentTurnId(sentId);
        return;
      }
      const paused = messageQueueRef.current.some((message) => message.paused);
      // While the agent works a message waits for its answer, as in any chat;
      // "Send now" on the queued message is how it joins the running task
      // instead (#2087) - see `sendQueuedNow`.
      // Queue when the agent is busy OR the socket is offline. The queue is
      // surfaced above the input as pending entries the user can cancel; the
      // drainer effect below pops the head as soon as the agent is idle.
      if (
        processingRef.current ||
        decidingApprovalRef.current !== null ||
        answeringQuestionRef.current !== null ||
        parkedQuestionRunRef.current !== null ||
        liveQuestionRef.current ||
        liveQuestionSubmission.current !== null ||
        stoppingRef.current !== null ||
        !sessionReadyRef.current ||
        !isConnected ||
        waitForRoomQueue ||
        (messageQueueRef.current.length > 0 && interruptedForRef.current === null)
      ) {
        const id = clientId();
        setQueue([
          ...messageQueueRef.current,
          {
            id,
            content,
            fileIds,
            files,
            mentions,
            ...(retryOf ? { retryOf, agentId: selectionApi.getState().selectedAgentId } : {}),
            ...(paused ? { paused: true } : {}),
            ...(thread ? { thread } : {}),
            ...(pendingReply && !retryOf ? { replyTo: pendingReply } : {}),
          },
        ]);
        if (!retryOf && replyTo === undefined && pendingReply && !thread)
          chatApi.getState().setReplyTo(null);
        return;
      }
      const sentId = doSend(
        content,
        fileIds,
        files,
        mentions,
        undefined,
        retryOf,
        thread,
        undefined,
        replyTo,
      );
      if (followMain) setSentTurnId(sentId);
    },
    [isConnected, doSend, sendInRoom, setQueue, selectionApi, chatApi],
  );

  /**
   * Send one queued message now rather than after the answer: into the running
   * task, where it reaches the model at its next step. A file cannot ride along
   * with a correction, so a message carrying one keeps its place in the queue;
   * with nothing running there is nothing to join, and the queue sends it anyway.
   */
  const sendQueuedNow = useCallback(
    (id: string) => {
      const queued = messageQueueRef.current.find((q) => q.id === id);
      // Mentions travel with a message, never with a correction: the steer frame
      // carries text alone, so one sent now would lose what it pointed at.
      if (
        !queued ||
        // Only the writer socket owns the steering inbox. A follower can
        // sometimes stop the turn, but steering would requeue the text last.
        followingRef.current !== null ||
        messageQueueRef.current.some((message) => message.paused) ||
        !isProcessing ||
        !isConnected ||
        queued.retryOf ||
        queued.roomUnconfirmed ||
        queued.fileIds?.length ||
        queued.mentions?.length ||
        // A steer carries text alone, so a quote would be dropped.
        queued.replyTo ||
        // A thread's reply is for that thread's agent, which may not be the one working.
        queued.thread
      )
        return;
      setQueue(messageQueueRef.current.filter((q) => q.id !== id));
      setSteers((waiting) => [...waiting, { id: clientId(), text: queued.content }]);
      sendMessage({ type: "steer", text: queued.content });
    },
    [isProcessing, isConnected, sendMessage, setQueue],
  );

  /** Move one queued message to another place in the queue, which is the order it is sent in. */
  const moveQueued = useCallback(
    (id: string, to: number) => {
      const queue = [...messageQueueRef.current];
      const from = queue.findIndex((q) => q.id === id);
      if (from < 0 || to < 0 || to >= queue.length || to === from) return;
      const [moved] = queue.splice(from, 1);
      queue.splice(to, 0, moved!);
      setQueue(queue);
    },
    [setQueue],
  );

  const cancelQueued = useCallback(
    (id: string) => setQueue(messageQueueRef.current.filter((q) => q.id !== id)),
    [setQueue],
  );

  /** Send a refused message again, in its place in the queue. */
  const retryQueued = useCallback(
    (id: string) => {
      setQueue(
        messageQueueRef.current.map((q) =>
          q.id === id ? { ...q, refused: undefined, roomUnconfirmed: undefined } : q,
        ),
      );
      setDrainTick((tick) => tick + 1);
    },
    [setQueue],
  );

  /**
   * Take the queue off the screen. Not off the device: the outbox is the
   * conversation's, and comes back when it is opened again - and a tenant's
   * whole copy is wiped with the rest of its state on a switch.
   */
  const clearQueued = useCallback(() => {
    if (queuedSendTimer.current !== null) clearTimeout(queuedSendTimer.current);
    queuedSendTimer.current = null;
    messageQueueRef.current = [];
    setQueuedMessages([]);
  }, []);

  // Whose queue is on screen. Opening a conversation brings its outbox back
  // from the device; a new chat that just got its id with its first message
  // takes what waits behind that message with it.
  useEffect(() => {
    const previous = outboxForRef.current;
    outboxForRef.current = activeConversationId;
    if (activeConversationId) {
      const refused = roomRefusals.current.get(activeConversationId);
      if (refused) {
        roomRefusals.current.delete(activeConversationId);
        setQueue([...refused, ...messageQueueRef.current]);
      }
    }
    if (previous === null && activeConversationId !== null && messageQueueRef.current.length) {
      void keepOutbox(null, []);
      void keepOutbox(activeConversationId, messageQueueRef.current);
      return;
    }
    let current = true;
    const stoppedAt = queueStopVersion.current;
    void keptOutbox(activeConversationId).then((kept) => {
      if (!current || kept.length === 0) return;
      // A room may reopen while its own socket echo or reconciliation is in flight.
      const currentIds = new Set(messageQueueRef.current.map((q) => q.id));
      const incoming = kept.filter(
        (q) => !roomPendingRef.current.has(q.id) && !currentIds.has(q.id),
      );
      if (!incoming.length) return;
      const onScreen = messageQueueRef.current;
      const restored =
        stoppedAt === queueStopVersion.current
          ? incoming
          : incoming.map((message) => ({ ...message, paused: true }));
      setQueue([...restored, ...onScreen]);
      // Nothing else the drainer watches moved: with a connection up and the
      // agent idle, it is this that sends them.
      setDrainTick((tick) => tick + 1);
    });
    return () => {
      current = false;
    };
  }, [activeConversationId, setQueue]);

  // A late echo or a transcript restored after an app restart can still
  // confirm a held post. Another member using the same client id cannot.
  useEffect(() => {
    if (!inRoom || !queueAccountId || !queuedMessages.some((q) => q.roomUnconfirmed)) return;
    const saved = new Set(
      messages
        .filter(
          (m) =>
            !m.isTemporaryId &&
            m.sender?.user_id === queueAccountId &&
            m.conversationId === activeConversationId,
        )
        .map((m) => m.clientMessageId),
    );
    const queue = messageQueueRef.current;
    const remaining = queue.filter((q) => !q.roomUnconfirmed || !saved.has(q.id));
    if (remaining.length !== queue.length) setQueue(remaining);
  }, [activeConversationId, inRoom, messages, queueAccountId, queuedMessages, setQueue]);

  // A room opened again while connected settles what the drop left of it.
  useEffect(() => {
    if (isConnected) void settleStrandedRoomPosts();
  }, [activeConversationId, isConnected, settleStrandedRoomPosts]);

  // A queued message belongs to the organization it was typed in. It sits in
  // this hook's own state until the socket comes back, so neither dropping the
  // query cache nor resetting the stores reaches it - switching organization
  // with the connection down left the message on screen and sent it as the new
  // tenant once their socket connected. An approval or a question waiting on
  // the previous organization's run is the same thing, one turn later.
  //
  // A layout effect rather than a write during render, because the queue lives
  // in a ref as well as in state and a ref may not be written while rendering.
  // Before the paint either way, so nothing of the previous tenant is shown.
  const queueBelongsTo = useRef(tenantId);
  const queueAccount = useRef(queueAccountId);
  useLayoutEffect(() => {
    if (queueBelongsTo.current === tenantId && queueAccount.current === queueAccountId) return;
    queueBelongsTo.current = tenantId;
    queueAccount.current = queueAccountId;
    decidedApprovalIdsRef.current = new Set();
    terminalRunIdsRef.current = new Set();
    roomPendingRef.current.clear();
    roomRefusals.current.clear();
    roomLookups.current.clear();
    stoppingRef.current = null;
    setIsStopping(false);
    setFollowing(null);
    clearQueued();
    setPendingApproval(null);
    setRoomDecisions({});
    setRoomWaiting({});
    setPendingQuestions(null);
    setSubmittingQuestions(false);
    liveQuestionSubmission.current = null;
    setParkedQuestion(null);
    parkedQuestionRunRef.current = null;
    setPendingConnection(null);
    setPendingComputerAccess(null);
    continueAfterComputerRef.current = null;
    computerRequestRef.current = null;
    offeredApprovalBatchesRef.current = new Set();
    decidingApprovalRef.current = null;
    setResumingDelegations(new Set());
    questionOfferedForRef.current = new Set();
    answeringQuestionRef.current = null;
    abandonRunAnswer();
    liveQuestionRef.current = false;
    runtimeQuestionIdRef.current = null;
    // A delegation belongs to a run in one organization, and to one conversation
    // inside it - the effect below is the other half of that sentence. Left on
    // screen it would show the previous tenant's specialist names and prompts to
    // the new one.
    setDelegations([]);
    // And the browse panel, which holds a screenshot of a page the previous
    // tenant's agent was looking at - the one piece of this state that is a
    // picture of somebody else's data.
    setBrowses([]);
    setWorkspaceActivity(null);
    seenWorkspaceCalls.current.clear();
    closeBrowserPanel();
  }, [tenantId, queueAccountId, clearQueued, closeBrowserPanel, abandonRunAnswer, setFollowing]);

  const queuedConversation = useRef(activeConversationId);
  useLayoutEffect(() => {
    const previous = queuedConversation.current;
    queuedConversation.current = activeConversationId;
    if (previous === activeConversationId) return;
    const justCreated =
      previous === null && createdConversationIdRef.current === activeConversationId;
    createdConversationIdRef.current = null;
    if (!justCreated) clearQueued();
  }, [activeConversationId, clearQueued]);

  // The other half: a delegation, an approval and a question all belong to a run in
  // *this* conversation, and all three are drawn over whatever transcript is on
  // screen. Switching to another conversation clears the messages and the queue and
  // used to leave them, so the previous thread's specialist names, prompts, streamed
  // answers and costs were drawn under the new one - until the next message, which is
  // the only other thing that clears them. Cleared here rather than on `complete`,
  // which the panels deliberately outlive: a background delegation reports after the
  // parent answered.
  //
  // The approval panel is the worst of the three, because it is not only stale but
  // actionable: an *approve* under another agent's transcript decides a call the
  // person is no longer looking at, and its `messageId` points into a conversation
  // whose messages are gone, so the step it settles is settled nowhere. It is not
  // lost by clearing it - the approvals queue holds the same rows, and reopening the
  // conversation is not what the decision needs. A question is cleared for the same
  // reason in reverse: answering it here would put words typed under one transcript
  // into a turn belonging to another.
  //
  // Not keyed by conversation, deliberately. A turn that creates its conversation
  // learns the id from `conversation_created` mid-stream, so the key would move under
  // panels that are already open and `applyDelegationFrame` would drop every frame
  // after it as naming a task it holds no panel for - a silent loss of the last thing
  // a specialist said, which is the failure this whole design exists to avoid. The
  // delegation and question panels are live state that no reload restores, so keeping
  // them for a conversation somebody may return to would also disagree with what that
  // reload shows; the approval panel is the one the restore effect below rebuilds
  // from the rows, which is why its guard is reset here - coming back to a still
  // parked conversation must offer the decision again.
  //
  // A layout effect for the reason the one above is one: before the paint, so no
  // frame of the previous conversation's panels is shown under this one's transcript.
  const panelsBelongTo = useRef(activeConversationId);
  useLayoutEffect(() => {
    const previous = panelsBelongTo.current;
    panelsBelongTo.current = activeConversationId;
    // `previous === null` is the turn that just created its conversation being told
    // its id, not a different conversation being opened - clearing there would throw
    // away the panels of the turn still streaming, and a first turn that parks on an
    // approval is exactly that turn.
    if (previous === activeConversationId || previous === null) return;
    stoppedMessageIdRef.current = null;
    stopConfirmedRef.current = false;
    stoppingRef.current = null;
    setIsStopping(false);
    setDelegations([]);
    setBrowses([]);
    setWorkspaceActivity(null);
    setSteers([]);
    closeBrowserPanel();
    setPendingApproval(null);
    setRoomDecisions({});
    setRoomWaiting({});
    setPendingQuestions(null);
    setSubmittingQuestions(false);
    liveQuestionSubmission.current = null;
    setParkedQuestion(null);
    parkedQuestionRunRef.current = null;
    setPendingConnection(null);
    setPendingComputerAccess(null);
    continueAfterComputerRef.current = null;
    computerRequestRef.current = null;
    // The card goes with the conversation it was in, and the run waiting on it
    // is told to carry on without - or it holds the turn open behind a card
    // nobody can see any more.
    if (awaitingConnectionRef.current) {
      awaitingConnectionRef.current = false;
      sendMessage({ type: "connect_account_response", connected: false });
    }
    if (awaitingComputerRef.current) {
      awaitingComputerRef.current = false;
      sendMessage({ type: "computer_access_response", granted: false });
    }
    setCompacting(null);
    setCompactionImpossible(null);
    setSandboxPreparing(false);
    setPersonalGaps([]);
    offeredApprovalBatchesRef.current = new Set();
    decidingApprovalRef.current = null;
    setResumingDelegations(new Set());
    // Both, or a question read for this conversation and dropped because the
    // person had moved on is never offered when they come back to it.
    questionOfferedForRef.current = new Set();
    answeringQuestionRef.current = null;
    abandonRunAnswer();
    liveQuestionRef.current = false;
    runtimeQuestionIdRef.current = null;
  }, [activeConversationId, closeBrowserPanel, sendMessage, abandonRunAnswer]);

  const { can, isLoaded: permissionsLoaded } = usePermissions();
  const { data: controlOrgs } = useOrganizationList();
  const savedControls = useSavedChatControls(
    can(Perm.approvalsDecide) &&
      controlOrgs?.find((org) => org.id === activeOrgId)?.chat_may_waive_approvals === true,
    askAllLocked,
  );
  useEffect(() => {
    modelProfileRef.current = savedControls.modelProfileId;
    approvalModeRef.current = savedControls.approvalMode;
  }, [savedControls.modelProfileId, savedControls.approvalMode]);

  const canDecide = can(Perm.approvalsDecide);

  // The other direction of `tool_approval_required`: that frame exists only for
  // whoever was watching when the run parked. A reloaded conversation carries
  // the parked state on its steps - the transcript stores them
  // `awaiting_approval` - but the panel with the decision was gone, so the only
  // way to finish the run was the approvals queue on another page (#601). This
  // asks the backend what the run is still waiting on and puts the panel back.
  //
  // Guarded per batch so a second park of the same run remains actionable:
  // `sendResumeDecisions` clears the panel before the steps stop reading
  // `awaiting_approval`, which is exactly the state this effect would otherwise
  // read as a reloaded parked run. Empty rows are left alone - a run decided
  // elsewhere but not yet resumed has nothing left to offer.
  useEffect(() => {
    if (
      !conversationKnown ||
      (!inRoom && pendingApproval !== null) ||
      continuingApproval ||
      !permissionsLoaded ||
      decidingApprovalRef.current
    )
      return;
    if (inRoom) {
      // A partial history page cannot disprove a parked run. Only dismiss a
      // panel on positive terminal evidence or an authoritative parked read.
      for (const message of messages) {
        const runId = message.runId;
        if (message.runFinished && runId && !terminalRunIdsRef.current.has(runId)) {
          terminalRunIdsRef.current.add(runId);
          forgetWaiting(runId);
        }
      }
    }
    const seenRuns = new Set<string>();
    const candidates = [...messages].reverse().flatMap((message) => {
      if (message.role !== "assistant" || !message.runId || seenRuns.has(message.runId)) return [];
      const calls = (message.toolCalls ?? []).filter((call) => call.status === "awaiting_approval");
      if (calls.length === 0 && message.runWaitingFor !== "approval") return [];
      // Run status is repeated on each segment. One lookup covers them all.
      seenRuns.add(message.runId);
      // Asked whatever the reader's role: a tool's name does not say whose account it
      // acts through, so only the server's rows say who may answer.
      const key = JSON.stringify([
        message.runId,
        calls.length ? calls.map((call) => call.id).sort() : ["run", message.id],
      ]);
      const offered = offeredApprovalBatchesRef.current;
      return offered.has(key) || (!canDecide && offered.has(notTheirs(key)))
        ? []
        : [{ message, key, runId: message.runId }];
    });
    const conversation = activeConversationId;
    let disposed = false;
    void (async () => {
      for (const { message, key, runId } of candidates) {
        if (disposed || panelsBelongTo.current !== conversation) return;
        if (terminalRunIdsRef.current.has(runId)) continue;
        // The transcript can be hydrated again while the read is in flight.
        // Share that read and only mark it handled when the current effect can
        // apply the response.
        const reads = parkedApprovalReadsRef.current;
        let request = reads.get(runId);
        if (request === undefined) {
          request = apiClient.get<ParkedCall[]>(`/runs/${runId}/parked`);
          reads.set(runId, request);
        }
        try {
          const parked = await request;
          if (disposed || panelsBelongTo.current !== conversation || decidingApprovalRef.current)
            return;
          if (terminalRunIdsRef.current.has(runId) || offeredApprovalBatchesRef.current.has(key))
            continue;
          offeredApprovalBatchesRef.current.add(key);
          const actionable = parked.filter((call) => !decidedApprovalIdsRef.current.has(call.id));
          if (actionable.length === 0) {
            if (inRoom) forgetWaiting(runId);
            continue;
          }
          if (!canDecide && !inRoom && !actionable.some((call) => call.may_decide === true)) {
            // Read again should the reader gain `approvals:decide` meanwhile.
            offeredApprovalBatchesRef.current.delete(key);
            offeredApprovalBatchesRef.current.add(notTheirs(key));
            continue;
          }
          const ids = new Set(actionable.map((call) => call.tool_call_id));
          const owner =
            messages.findLast(
              (segment) =>
                segment.runId === runId && segment.toolCalls?.some((call) => ids.has(call.id)),
            ) ?? message;
          for (const call of owner.toolCalls ?? []) {
            if (ids.has(call.id) && ["unfinished", "pending", "running"].includes(call.status))
              updateToolCallPart(owner.id, call.id, { status: "awaiting_approval" });
          }
          const offered: PendingApproval = {
            actionRequests: actionable.map((call) => ({
              id: call.id,
              tool_call_id: call.tool_call_id ?? "",
              tool_name: call.tool_name,
              subagent_name: call.subagent_name,
              subagent_agent_id: call.subagent_agent_id,
              can_remember: call.can_remember,
              args: call.tool_args,
              capability_tool_id: call.capability_tool_id,
              context: call.context,
              account: call.account,
              content_hidden: call.content_hidden,
              always_asks: call.always_asks,
              platform_call: call.platform_call,
              may_decide: call.may_decide,
              may_approve: call.may_approve,
              waits_for: call.waits_for,
            })),
            reviewConfigs: actionable.map((call) => ({
              tool_name: call.tool_name,
              allow_edit: false,
            })),
            runId,
            messageId: owner.id,
          };
          offerApproval(offered);
          if (!inRoom) return;
        } catch (error) {
          // Another person's run in a shared chat is refused for good; anything else
          // stays eligible for a later transcript refresh.
          if (error instanceof ApiError && error.status === 403 && !disposed) {
            offeredApprovalBatchesRef.current.add(key);
            if (inRoom) forgetWaiting(runId);
          }
        } finally {
          if (reads.get(runId) === request) reads.delete(runId);
        }
      }
    })();
    return () => {
      disposed = true;
    };
  }, [
    messages,
    pendingApproval,
    offerApproval,
    forgetWaiting,
    roomReconnect,
    continuingApproval,
    permissionsLoaded,
    canDecide,
    inRoom,
    conversationKnown,
    activeConversationId,
    updateToolCallPart,
  ]);

  /** Record one decision on the `approvals` row it belongs to. */
  const decideApproval = useCallback(
    (approvalId: string, decision: Decision) =>
      apiClient.post<ToolApproval>(`/approvals/${approvalId}`, {
        approved: decision.type === "approve",
        ...(decision.remember_scope ? { remember_scope: decision.remember_scope } : {}),
        ...(decision.type === "reject" && decision.note ? { note: decision.note } : {}),
      }),
    [],
  );

  /** Continue a run whose parked calls have all been decided.
   *
   * Answers with the resumed turn, not an acknowledgement: `resume_run` executes
   * the agent and returns its output, so the continuation is in this response and
   * nothing needs to be waited for. */
  const resumeRun = useCallback(
    (runId: string) => apiClient.post<ResumedRun>(`/runs/${runId}/resume`),
    [],
  );

  /**
   * Draw what a continued run did, however it was continued - decided approvals,
   * or an answered question - and put back whatever it is now waiting on.
   *
   * `settledIds` are the steps already on screen in the message that parked: the
   * continuation reports them too, and drawing them again would put one call in
   * the turn twice.
   */
  const showContinuation = useCallback(
    (resumed: ResumedRun, runId: string, settledIds: Set<string>) => {
      // Live socket frames may already have drawn this segment. Reconcile the
      // terminal result into it so the continuation appears only once.
      const streamed = streamedResumesRef.current.delete(runId);
      if (resumed.status !== "awaiting_approval" && resumed.status !== "awaiting_answer") {
        if (resumed.status && resumed.status !== "running") terminalRunIdsRef.current.add(runId);
        const finishedConversation = conversationId || activeConversationId;
        if (finishedConversation) useWorkingStore.getState().finish(finishedConversation, runId);
      }

      // A delegate can settle before its parent reaches a new approval. HTTP
      // resumes carry those outcomes explicitly because no completion frame arrives.
      setDelegations((current) =>
        resolveAwaitingOnResume(current, resumed.status, resumed.delegations),
      );
      // A continuation can stop again: the agent reaches a second gated call and
      // parks on it. Nothing announces that here - the resume ran over HTTP, so
      // no `tool_approval_required` frame arrives - so the panel used to close on
      // a run that was still blocked, and the only way to finish it was the
      // approvals queue on another page.
      const parkedAgain = resumed.parked ?? [];
      const parkedAgainIds = new Set(parkedAgain.map((call) => call.tool_call_id));
      // And it can ask again: a question its person is not here to answer live,
      // because the continuation runs over HTTP (#2064).
      const askedAgain = resumed.questions ?? [];
      const askedAgainIds = new Set(askedAgain.map((question) => question.tool_call_id));
      // What the continuation did, as steps. Nothing else carries them: the
      // agent ran inside the resume request, so its `tool_call` frames went to
      // that response and not to this socket. Drawing only the answer left the
      // second half of the turn missing - approve a command and nothing appears
      // to run, then a second approval arrives for a step nobody has seen, and
      // the transcript ends with a reply that accounts for neither.
      //
      // The calls just decided are dropped: their steps are already on screen in
      // the message that parked, and were marked finished above.
      const steps: ToolCall[] = (resumed.steps ?? [])
        .filter((step) => !settledIds.has(step.tool_call_id))
        .map((step) => ({
          id: step.tool_call_id,
          name: step.tool_name,
          tool_id: step.tool_id,
          presentation_kind: step.presentation_kind,
          ui_visibility: step.ui_visibility ?? null,
          args: step.args,
          result: step.result ?? undefined,
          // A call with a pending approval against it has not run and never
          // will until somebody decides - the state the panel below is asking
          // about, not a spinner that resolves.
          status: parkedAgainIds.has(step.tool_call_id)
            ? "awaiting_approval"
            : askedAgainIds.has(step.tool_call_id)
              ? "awaiting_answer"
              : "completed",
        }));
      const usage: TurnUsage = {
        input_tokens: resumed.input_tokens,
        output_tokens: resumed.output_tokens,
        cache_read_tokens: resumed.cache_read_tokens ?? null,
        cache_write_tokens: resumed.cache_write_tokens ?? null,
        cost_usd: resumed.cost_usd ?? null,
        cost_is_partial: resumed.cost_is_partial,
        // A resume is not told where the run stands against its budget, and
        // an invented percentage is worse than a bar that is not drawn.
        budget_percent: null,
        agent_budget_percent: null,
        sandbox: null,
        context: null,
      };
      setLiveUsage({ conversationId: conversationId || activeConversationId, usage });
      // HTTP and socket delivery can arrive in either order. Reuse only a new
      // continuation segment: the older parked segment has the same run id but
      // contains the calls just decided. If no streamed segment exists yet,
      // retain the HTTP result until the persisted message reconciles it.
      const streamedMessage = streamed
        ? [...chatApi.getState().messages]
            .reverse()
            .find(
              (message) =>
                message.role === "assistant" &&
                message.runId === runId &&
                !message.toolCalls?.some((call) => settledIds.has(call.id)),
            )
        : undefined;
      const continuation = streamedMessage?.id ?? clientId();
      if (streamed && streamedMessage) {
        updateMessage(streamedMessage.id, (message) => ({
          ...message,
          isStreaming: false,
          usage,
          runWaitingFor:
            parkedAgain.length > 0 ? "approval" : askedAgain.length > 0 ? "answer" : undefined,
        }));
        const outcomes = new Map(steps.map((step) => [step.id, step]));
        for (const call of streamedMessage.toolCalls ?? []) {
          if (call.status === "completed" || call.status === "error") continue;
          const result = outcomes.get(call.id)?.result;
          if (parkedAgainIds.has(call.id))
            updateToolCallPart(streamedMessage.id, call.id, { status: "awaiting_approval" });
          else if (askedAgainIds.has(call.id))
            updateToolCallPart(streamedMessage.id, call.id, { status: "awaiting_answer" });
          else if (result != null)
            updateToolCallPart(streamedMessage.id, call.id, { status: "completed", result });
        }

        onTurnInterrupted?.();
      } else if (steps.length > 0 || resumed.output) {
        // A finished assistant message, which is also what makes the file panel
        // re-read: `turns` counts those, and a resumed call is usually the one
        // that was gated - an `execute`, a write - so the workspace beside the
        // transcript is exactly what changed.
        addMessage({
          id: continuation,
          isLocalContinuation: true,
          role: "assistant",
          content: resumed.output,
          toolCalls: steps,
          parts: buildAssistantParts(steps, resumed.output, continuation),
          timestamp: new Date(),
          conversationId: conversationId || undefined,
          // The same run as the turn that parked, which is what draws the two as
          // one turn instead of as two agents answering the same question.
          runId,
          // What the run has cost *in total*, which is what the row carries -
          // the continuation's own share would read as the price of the whole
          // answer. Drawn once, under the end of the turn; the figure the
          // parked segment recorded is superseded rather than added to.
          usage,
          // The agent that was answering when the run parked. Without it the
          // continuation rendered under the generic robot with no name beside it,
          // so the second half of one turn looked like a different agent had
          // written it - the same turn, two faces.
          agentId: turnAgentIdRef.current ?? undefined,
        });
      }
      if (parkedAgain.length > 0) {
        offeredApprovalBatchesRef.current.add(
          JSON.stringify([runId, parkedAgain.map((call) => call.tool_call_id ?? "").sort()]),
        );
        offerApproval({
          actionRequests: parkedAgain.map((call) => ({
            id: call.id,
            tool_call_id: call.tool_call_id ?? "",
            tool_name: call.tool_name,
            subagent_name: call.subagent_name,
            subagent_agent_id: call.subagent_agent_id,
            can_remember: call.can_remember,
            args: call.tool_args,
            capability_tool_id: call.capability_tool_id,
            context: call.context,
            account: call.account,
            content_hidden: call.content_hidden,
            always_asks: call.always_asks,
            platform_call: call.platform_call,
            may_decide: call.may_decide,
            may_approve: call.may_approve,
          })),
          reviewConfigs: parkedAgain.map((call) => ({
            tool_name: call.tool_name,
            allow_edit: false,
          })),
          runId,
          // The message the new step was just drawn in, not the one that parked
          // first. Deciding writes the outcome back onto the step it belongs to,
          // and pointing at the older message meant every decision after the
          // first landed on a tool call that message does not contain.
          messageId: continuation,
        });
      }
      // The continuation spent money too, and it reports the run's total rather
      // than its own share - which is exactly why this re-reads the sum instead
      // of adding to it. See `refreshConversationCost`.
      if (askedAgain.length > 0) {
        offerParkedQuestion(askedAgain, runId, continuation);
      }
      void refreshConversationCost();
    },
    [
      addMessage,
      updateMessage,
      chatApi,
      updateToolCallPart,
      conversationId,
      activeConversationId,
      offerParkedQuestion,
      offerApproval,
      refreshConversationCost,
      onTurnInterrupted,
    ],
  );

  // The same for a question: an agent asked something and its person left
  // before answering, so the run parked on it (#2064). Reopening the
  // conversation is where the card comes back - and only for the person asked,
  // which the endpoint decides by answering everybody else with nothing.
  useEffect(() => {
    if (
      !isConnected ||
      pendingQuestions !== null ||
      isProcessing ||
      answeringQuestionRef.current !== null
    )
      return;
    const conversation = activeConversationId;
    const askedMessage = [...messages]
      .reverse()
      .find(
        (message) =>
          message.role === "assistant" &&
          message.runId !== undefined &&
          !questionOfferedForRef.current.has(message.runId) &&
          !terminalRunIdsRef.current.has(message.runId) &&
          (message.conversationId === undefined ||
            message.conversationId === activeConversationId) &&
          (message.runWaitingFor === "answer" ||
            (message.toolCalls ?? []).some((call) => call.status === "awaiting_answer")),
      );
    const linked = conversation ? requestedQuestionRunId : null;
    const requested =
      linked && !questionOfferedForRef.current.has(linked) && !terminalRunIdsRef.current.has(linked)
        ? linked
        : null;
    const runId = requested ?? askedMessage?.runId;
    if (runId === undefined) return;
    questionOfferedForRef.current.add(runId);
    let settled = false;
    let cancelled = false;
    const account = useAuthStore.getState().user?.id;
    const organization = useOrgStore.getState().activeOrgId;
    void (async () => {
      try {
        // An Inbox link works even when that run is outside the loaded transcript.
        const path = `/runs/${encodeURIComponent(runId)}/questions`;
        const asked =
          requested && conversation
            ? await apiClient.get<ParkedQuestion[]>(path, {
                params: { conversation_id: conversation },
              })
            : await apiClient.get<ParkedQuestion[]>(path);
        if (
          cancelled ||
          panelsBelongTo.current !== conversation ||
          useAuthStore.getState().user?.id !== account ||
          useOrgStore.getState().activeOrgId !== organization
        )
          return;
        settled = true;
        if (asked.length === 0) {
          // A stale explicit link must not suppress a different saved question.
          setQuestionRestoreTick((tick) => tick + 1);
          return;
        }
        const message =
          askedMessage?.runId === runId
            ? askedMessage
            : chatApi
                .getState()
                .messages.findLast((item) => item.role === "assistant" && item.runId === runId);
        offerParkedQuestion(asked, runId, message?.id ?? null);
      } catch {
        // Quiet, like the approval restore above: the transcript still says the
        // step is waiting, and a toast over it buys nothing. Unmarked so the next
        // render - or reopening the conversation - tries again.
        if (!cancelled) questionOfferedForRef.current.delete(runId);
      }
    })();
    return () => {
      cancelled = true;
      if (!settled) questionOfferedForRef.current.delete(runId);
    };
  }, [
    questionRestoreTick,
    messages,
    pendingQuestions,
    isProcessing,
    isConnected,
    activeConversationId,
    requestedQuestionRunId,
    chatApi,
    offerParkedQuestion,
  ]);

  // Stop belongs to the run's owner independently of the decision panel.
  // Query owns retries and cancellation; deriving the control from the current
  // permission and transcript prevents late responses from reviving stale UI.
  const stopAccountId = useAuthStore((state) => state.user?.id ?? null);
  const stopCandidates = useMemo(() => {
    const candidates = new Map<string, { runId: string; messageId: string }>();
    if (!permissionsLoaded || isProcessing || pendingApproval !== null || pendingQuestions !== null)
      return [];
    for (const message of [...messages].reverse()) {
      if (message.runId === undefined || candidates.has(message.runId)) continue;
      if (
        message.runWaitingFor !== undefined ||
        (message.toolCalls ?? []).some(
          (call) => call.status === "awaiting_approval" || call.status === "awaiting_answer",
        )
      ) {
        candidates.set(message.runId, { runId: message.runId, messageId: message.id });
      }
    }
    return [...candidates.values()];
  }, [messages, permissionsLoaded, isProcessing, pendingApproval, pendingQuestions]);
  const stopAuthority = useQueries({
    queries: stopCandidates.map(({ runId }) => ({
      queryKey: qk.runs.canStop(tenantId, stopAccountId, runId),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        apiClient.get<boolean>(`/runs/${runId}/can-stop`, { signal }),
      retry: 2,
    })),
  });
  const cancellableParked =
    stopCandidates.find(
      (_, index) =>
        stopAuthority[index]?.isSuccess &&
        !stopAuthority[index]?.isFetching &&
        stopAuthority[index]?.data === true,
    ) ?? null;

  const sendResumeDecisions = useCallback(
    async (decisions: Decision[], requests?: ActionRequest[], roomRunId?: string) => {
      if (stoppingRef.current !== null || decidingApprovalRef.current) return;
      // Read from state and listed in the deps below. A ref would avoid
      // rebuilding this callback, but it cannot be written during render - and
      // rebuilding it is harmless: it is only ever passed down as a prop.
      const parked = roomRunId === undefined ? pendingApproval : (roomWaiting[roomRunId] ?? null);
      // `requests` is the part of the batch this person may answer, when not all of it.
      const deciding = requests ?? parked?.actionRequests ?? [];
      if (parked === null || decisions.length !== deciding.length) return;
      if (
        roomRunId !== undefined &&
        deciding.some(
          (request) =>
            !parked.actionRequests.some(
              (call) => call.id === request.id && call.may_decide === true,
            ),
        )
      )
        return;
      // A click consumes the batch before React can render another handler.
      // HTTP continuations can park again without a WebSocket approval frame.
      const decisionToken = {};
      decidingApprovalRef.current = decisionToken;
      setContinuingApproval(true);
      offeredApprovalBatchesRef.current.add(
        JSON.stringify([
          parked.runId,
          parked.actionRequests.map((request) => request.tool_call_id).sort(),
        ]),
      );
      if (inRoomRef.current) forgetWaiting(parked.runId);
      else setPendingApproval(null);

      // The same endpoints the approvals queue uses. This used to send a
      // `resume` frame over the WebSocket, which the server silently ignores -
      // so the panel reported "3 approved" and nothing whatsoever happened.
      // Recording the decision on the row is also what keeps the queue, the
      // audit entry and the email honest about what was decided.
      const savedDecisions = [...(parked.savedDecisions ?? [])];
      let continuesInChat = parked.continuesInChat ?? false;
      const recordDecision = (request: ActionRequest, approved: boolean) => {
        savedDecisions.push({ request, approved });
        decidedApprovalIdsRef.current.add(request.id);
        // The parked turn has already ended, so the live message ref is null.
        if (parked.messageId !== null) {
          updateToolCallPart(parked.messageId, request.tool_call_id, {
            status: approved ? "running" : "error",
            result: approved ? undefined : "Refused",
          });
        }
      };
      try {
        // A run asked in a chat is continued by the server, so every answer
        // here says so and the browser must not resume it as well.
        for (const [index, request] of deciding.entries()) {
          const decision = decisions[index]!;
          const decided = await decideApproval(request.id, decision);
          recordDecision(request, decision.type === "approve");
          if (decided?.continues_in_chat) continuesInChat = true;
        }
        const waiting = parked.actionRequests.filter(
          (request) => !decidedApprovalIdsRef.current.has(request.id),
        );
        if (waiting.length > 0) {
          // The rest is for somebody who may decide it; the run continues after them.
          if (decidingApprovalRef.current === decisionToken) {
            offerApproval({
              ...parked,
              actionRequests: waiting,
              savedDecisions,
              continuesInChat,
            });
          }
          return;
        }
        await clearApprovalNotice(queryClient, activeConversationId, parked.runId);
        void queryClient.invalidateQueries({ queryKey: qk.runs.all() });
        if (continuesInChat) {
          // Approval queues the continuation; it does not complete the tool.
          // Persisted run updates replace these pending steps with their actual
          // results when the worker executes them.
          // Delegation panels are left alone: none of them says which run it
          // belongs to, and closing by guess would relabel another run's.
          if (decidingApprovalRef.current === decisionToken) {
            onTurnInterrupted?.();
          }
          return;
        }
        // Once, after all of them: the run continues when nothing is left
        // parked, and resuming per decision would start it while calls it has
        // not been told about are still waiting.
        if (decidingApprovalRef.current === decisionToken) {
          setResumingDelegations(
            new Set(
              delegations
                .filter(
                  (delegation) =>
                    delegation.status === "awaiting_approval" && delegation.mode === "sync",
                )
                .map((delegation) => delegation.taskId),
            ),
          );
        }
        // HTTP resumes do not stream frames to this socket. Keep the turn live
        // so transcript refreshes cannot replace it with its old parked snapshot.
        if (decidingApprovalRef.current === decisionToken && parked.messageId !== null) {
          updateMessage(parked.messageId, (message) => ({
            ...message,
            isStreaming: true,
            runWaitingFor: undefined,
          }));
        }
        const resumed = await resumeRun(parked.runId);
        // Approved calls are marked finished here rather than left `running`. The
        // resume ran over HTTP, so their `tool_result` frames went to that response
        // and not to this socket - a step set running when the decision was recorded
        // would spin for the rest of the session waiting for one that cannot arrive.
        //
        // With what they returned, which arrives in that same response. The call a
        // person reviewed was made by the execution that parked, so the resume
        // produces only its return - it belongs to this step rather than to a new
        // one, and without it the one call somebody deliberately looked at was the
        // one that opened onto nothing.
        const settled = new Map((resumed.settled ?? []).map((call) => [call.tool_call_id, call]));
        if (parked.messageId !== null) {
          const id = parked.messageId;
          for (const { request, approved } of savedDecisions) {
            if (approved) {
              updateToolCallPart(id, request.tool_call_id, {
                status: "completed",
                result: settled.get(request.tool_call_id)?.result,
              });
            }
          }
        }
        if (decidingApprovalRef.current === decisionToken) {
          showContinuation(
            resumed,
            parked.runId,
            new Set(savedDecisions.map(({ request }) => request.tool_call_id)),
          );
        }
      } catch (error) {
        if (decidingApprovalRef.current !== decisionToken) return;
        const terminalStatus = resumeFailureStatus(error);
        if (terminalStatus !== null) {
          // The continuation itself failed. The backend recorded the run terminal
          // and committed it before re-raising, so the run is no longer parked and
          // this resume cannot be retried - restoring the approval would only offer
          // a button that 400s. Close the delegate panels to that outcome instead,
          // the closing the resume answer would have carried had it returned, and
          // still surface the failure (agenticos#262).
          setDelegations((current) => resolveAwaitingOnResume(current, terminalStatus));
          toast.error(getErrorMessage(error, tErrors));
          return;
        }
        // A concurrent reviewer (or a POST whose reply was lost) may have saved
        // a different choice. Show that outcome before letting anyone continue.
        const details = error instanceof ApiError && error.status === 400 ? error.details : null;
        const alreadyDecided = parked.actionRequests.find(
          (request) => request.id === details?.approval_id,
        );
        if (alreadyDecided && (details?.status === "approved" || details?.status === "rejected")) {
          recordDecision(alreadyDecided, details.status === "approved");
          continuesInChat = details.continues_in_chat === true;
        }
        // The decision failed to record, or the resume could not be built (a secret
        // deleted since the park): the run is still parked, so put the approval back
        // rather than swallowing it - a panel that vanished is a person believing
        // they unblocked it, and the retry can now succeed.
        offerApproval({
          ...parked,
          actionRequests: parked.actionRequests.filter(
            (request) => !decidedApprovalIdsRef.current.has(request.id),
          ),
          savedDecisions,
          continuesInChat,
        });
        toast.error(getErrorMessage(error, tErrors));
      } finally {
        if (decidingApprovalRef.current === decisionToken) {
          if (parked.messageId !== null) {
            updateMessage(parked.messageId, (message) => ({ ...message, isStreaming: false }));
          }
          decidingApprovalRef.current = null;
          setContinuingApproval(false);
          setResumingDelegations(new Set());
          setDrainTick((tick) => tick + 1);
        }
      }
    },
    [
      pendingApproval,
      offerApproval,
      roomWaiting,
      forgetWaiting,
      delegations,
      queryClient,
      activeConversationId,
      updateToolCallPart,
      updateMessage,
      decideApproval,
      resumeRun,
      showContinuation,
      onTurnInterrupted,
      tErrors,
    ],
  );

  /** Answer a question a run parked on, which continues the run (#2064). */
  const answerParkedQuestion = useCallback(
    async (parked: NonNullable<typeof parkedQuestion>, answers: AskUserAnswer[]) => {
      const ticket = {};
      const questionBatch = liveQuestionBatchId.current;
      answeringQuestionRef.current = ticket;
      const conversation = activeConversationId;
      const tenant = queueBelongsTo.current;
      const account = useAuthStore.getState().user?.id;
      const organization = useOrgStore.getState().activeOrgId;
      const stillHere = () =>
        answeringQuestionRef.current === ticket &&
        panelsBelongTo.current === conversation &&
        (conversationApi.getState().currentConversationId ?? conversationId ?? null) ===
          conversation &&
        queueBelongsTo.current === tenant &&
        useOrgStore.getState().activeOrgId === organization &&
        useAuthStore.getState().user?.id === account;
      const asked = pendingQuestions;
      const stream = { started: false };
      const messageId = () =>
        chatApi
          .getState()
          .messages.findLast(
            (message) =>
              message.runId === parked.runId &&
              message.toolCalls?.some((call) =>
                parked.calls.some((asked) => asked.toolCallId === call.id),
              ),
          )?.id ?? parked.messageId;
      // Keep the question and choices on screen until the server accepts them.
      setSubmittingQuestions(true);
      const setStatus = (status: "running" | "awaiting_answer") => {
        for (const call of parked.calls) {
          updateToolCallPart(messageId(), call.toolCallId, { status });
        }
      };
      // The card's answers are in the order of its questions, which is the
      // order of the calls; each call takes its own slice back.
      const responses: Record<string, AskUserAnswer[]> = {};
      let offset = 0;
      for (const call of parked.calls) {
        responses[call.toolCallId] = answers.slice(offset, offset + call.count);
        offset += call.count;
      }
      try {
        processingRef.current = true;
        setIsProcessing(true);
        sessionReadyRef.current = false;
        setSessionReady(false);
        const resumed = await new Promise<ResumedRun>((resolve, reject) => {
          const requestId = clientId();
          pendingRunAnswerRef.current = {
            requestId,
            runId: parked.runId,
            stream,
            resolve,
            reject,
            accepted: () => {
              if (!stillHere()) return;
              void queryClient.invalidateQueries({ queryKey: qk.conversations.waitingQuestions() });
              // This marker arrives only after the runner admits the answers.
              // The correlated result follows the whole continuation, which may
              // run for minutes or ask another question in a different message.
              if (liveQuestionBatchId.current === questionBatch) setPendingQuestions(null);
              setParkedQuestion(null);
              parkedQuestionRunRef.current = null;
              updateMessage(messageId(), (message) => ({
                ...message,
                runWaitingFor: undefined,
              }));
              let answerOffset = 0;
              for (const call of parked.calls) {
                updateToolCallPart(messageId(), call.toolCallId, {
                  status: "completed",
                  result: questionAnswerResult(
                    (asked ?? []).slice(answerOffset, answerOffset + call.count),
                    answers.slice(answerOffset, answerOffset + call.count),
                  ),
                });
                answerOffset += call.count;
              }
            },
          };
          sendMessage({
            type: "answer_run",
            request_id: requestId,
            run_id: parked.runId,
            responses,
          });
        });
        if (!stillHere()) return;
        void queryClient.invalidateQueries({ queryKey: qk.conversations.waitingQuestions() });
        // A continuation can ask again before the previous answer result arrives.
        // That result owns the parked card, not the newer live question batch.
        if (liveQuestionBatchId.current === questionBatch) {
          setPendingQuestions(null);
          setSubmittingQuestions(false);
        }
        setParkedQuestion(null);
        parkedQuestionRunRef.current = null;
        updateMessage(messageId(), (message) => ({ ...message, runWaitingFor: undefined }));
        let settledOffset = 0;
        for (const call of parked.calls) {
          const settled = (resumed.settled ?? []).find(
            (settledCall) => settledCall.tool_call_id === call.toolCallId,
          );
          updateToolCallPart(messageId(), call.toolCallId, {
            status: "completed",
            result:
              settled?.result ??
              questionAnswerResult(
                (asked ?? []).slice(settledOffset, settledOffset + call.count),
                answers.slice(settledOffset, settledOffset + call.count),
              ),
          });
          settledOffset += call.count;
        }
        showContinuation(
          resumed,
          parked.runId,
          new Set(parked.calls.map((call) => call.toolCallId)),
        );
        if (resumed.continues_in_chat) toast.info(t("answerAlsoInTheChat"));
      } catch (error) {
        if (!stillHere()) return;
        if (error instanceof RunAnswerInterrupted) {
          // Acceptance is unknown. Reconnect restores only what the persisted
          // run is still waiting on; submitted answers are never resent.
          if (liveQuestionBatchId.current === questionBatch) setPendingQuestions(null);
          setParkedQuestion(null);
          parkedQuestionRunRef.current = null;
          questionOfferedForRef.current.delete(parked.runId);
          return;
        }
        toast.error(getErrorMessage(error, tErrors));
        // The continuation itself failed and the backend recorded the run
        // terminal: there is no question left to answer.
        const terminalStatus = resumeFailureStatus(error);
        if (terminalRunIdsRef.current.has(parked.runId) || terminalStatus !== null) {
          terminalRunIdsRef.current.add(parked.runId);
          const currentRun = chatApi
            .getState()
            .messages.find((message) => message.id === currentMessageIdRef.current)?.runId;
          if (liveQuestionBatchId.current === questionBatch || currentRun === parked.runId) {
            setPendingQuestions(null);
            liveQuestionRef.current = false;
            runtimeQuestionIdRef.current = null;
            setPendingConnection(null);
          }
          setParkedQuestion(null);
          parkedQuestionRunRef.current = null;
          abandonOpenCalls(messageId());
          const streamedMessageId = stream.started ? currentMessageIdRef.current : null;
          if (streamedMessageId !== null) {
            updateMessage(streamedMessageId, (message) => ({ ...message, isStreaming: false }));
            abandonOpenCalls(streamedMessageId);
          }
          if (stream.started)
            setDelegations((current) =>
              terminalStatus === null
                ? closeOpenDelegations(current)
                : resolveAwaitingOnResume(closeOpenDelegations(current), terminalStatus),
            );
          onTurnInterrupted?.();
          return;
        }
        // An acknowledged refusal before execution leaves the run parked, so
        // its question can be answered again after the server becomes ready.
        if (liveQuestionBatchId.current === questionBatch) {
          setPendingQuestions(asked);
          setParkedQuestion(parked);
          parkedQuestionRunRef.current = parked.runId;
        } else {
          setParkedQuestion(null);
          parkedQuestionRunRef.current = null;
        }
        setStatus("awaiting_answer");
      } finally {
        if (answeringQuestionRef.current === ticket) {
          answeringQuestionRef.current = null;
          const currentRun = chatApi
            .getState()
            .messages.find((message) => message.id === currentMessageIdRef.current)?.runId;
          const terminalQuestion =
            terminalRunIdsRef.current.has(parked.runId) && currentRun === parked.runId;
          if (liveQuestionBatchId.current === questionBatch || terminalQuestion) {
            setSubmittingQuestions(false);
            const following = !stream.started && followingRef.current !== null;
            processingRef.current = following;
            setIsProcessing(following);
            if (stream.started) {
              setCurrentMessageId(null);
              resumedRunIdRef.current = undefined;
            }
          }
          setDrainTick((tick) => tick + 1);
        }
      }
    },
    [
      pendingQuestions,
      activeConversationId,
      conversationId,
      conversationApi,
      sendMessage,
      setCurrentMessageId,
      updateToolCallPart,
      updateMessage,
      showContinuation,
      abandonOpenCalls,
      queryClient,
      chatApi,
      onTurnInterrupted,
      tErrors,
      t,
    ],
  );

  const sendAskUserResponses = useCallback(
    (answers: AskUserAnswer[]) => {
      if (stoppingRef.current !== null || !isConnected) return;
      if (parkedQuestion !== null && !liveQuestionRef.current) {
        if (answeringQuestionRef.current !== null) return;
        void answerParkedQuestion(parkedQuestion, answers);
        return;
      }
      if (!liveQuestionRef.current || liveQuestionSubmission.current !== null) return;
      liveQuestionRef.current = false;
      const requestId = liveQuestionBatchId.current ?? clientId();
      liveQuestionSubmission.current = {
        requestId,
        messageId: currentMessageIdRef.current,
        questions: pendingQuestions ?? [],
        answers,
        toolCallIds: (
          chatApi.getState().messages.find((message) => message.id === currentMessageIdRef.current)
            ?.toolCalls ?? []
        )
          .filter(
            (call) =>
              call.status === "awaiting_answer" && toolLookupName(call) === "ask_user_question",
          )
          .map((call) => call.id),
      };
      setSubmittingQuestions(true);
      sendMessage({
        type: "ask_user_response",
        request_id: requestId,
        answers,
        ...(runtimeQuestionIdRef.current
          ? { runtime_question_id: runtimeQuestionIdRef.current }
          : {}),
      });
    },
    [parkedQuestion, answerParkedQuestion, isConnected, sendMessage, pendingQuestions, chatApi],
  );

  /** Release a run paused on `connect_account`: `true` once connected, `false` to go on without. */
  const sendConnectionResponse = useCallback(
    (connected: boolean) => {
      if (stoppingRef.current !== null) return;
      if (!isConnected) return;
      setPendingConnection(null);
      awaitingConnectionRef.current = false;
      sendMessage({ type: "connect_account_response", connected });
    },
    [isConnected, sendMessage],
  );

  /** Release a run paused on `computer_access`: `true` once a folder or the computer was granted. */
  const sendComputerAccessResponse = useCallback(
    (granted: boolean) => {
      if (stoppingRef.current !== null) return;
      if (!isConnected) return;
      if (!awaitingComputerRef.current || computerRequestRef.current !== pendingComputerAccess)
        return;
      setPendingComputerAccess(null);
      computerRequestRef.current = null;
      awaitingComputerRef.current = false;
      if (granted && continueAfterComputerRef.current === null) {
        continueAfterComputerRef.current = {
          agentId: pendingComputerAccess?.agent_id ?? turnAgentIdRef.current,
        };
      }
      sendMessage({ type: "computer_access_response", granted });
    },
    [isConnected, sendMessage, pendingComputerAccess],
  );

  /** Clear a stream this tab no longer follows. Committed questions can be
   *  restored from the saved run after a transport drop.
   */
  const endTurnLocally = useCallback(
    (preserveQuestion = false) => {
      if (!preserveQuestion) {
        answeringQuestionRef.current = null;
        abandonRunAnswer();
      }
      liveQuestionRef.current = false;
      runtimeQuestionIdRef.current = null;
      processingRef.current = false;
      if (currentMessageIdRef.current) {
        updateMessage(currentMessageIdRef.current, (msg) => ({ ...msg, isStreaming: false }));
        abandonOpenCalls(currentMessageIdRef.current);
      }
      setCurrentMessageId(null);
      currentGroupIdRef.current = null;
      setIsProcessing(false);
      setCompacting(null);
      setPendingApproval(null);
      if (!preserveQuestion || parkedQuestion === null) {
        setPendingQuestions(null);
        setParkedQuestion(null);
        parkedQuestionRunRef.current = null;
      }
      setPendingConnection(null);
      setPendingComputerAccess(null);
      continueAfterComputerRef.current = null;
      computerRequestRef.current = null;
      awaitingConnectionRef.current = false;
      awaitingComputerRef.current = false;
      setDelegations(closeOpenDelegations);
      // A dropped socket can no longer bring `sandbox_ready`, and the next turn
      // on the open sandbox sends no preparation frames to clear it (#2251).
      setSandboxPreparing(false);
    },
    [updateMessage, abandonOpenCalls, setCurrentMessageId, parkedQuestion, abandonRunAnswer],
  );

  const stopGeneration = useCallback(() => {
    if (stoppingRef.current !== null) return;
    pauseQueued();
    continueAfterComputerRef.current = null;
    computerRequestRef.current = null;
    const submittedAnswer = pendingRunAnswerRef.current;
    const requestSocketStop = () => {
      if (!sendMessage({ type: "stop" })) {
        toast.error(t("stopNotSent"));
        return;
      }
      if (
        submittedAnswer === null &&
        !processingRef.current &&
        currentMessageIdRef.current === null
      )
        return;
      stoppingRef.current = {
        kind: "socket",
        conversationId: conversationApi.getState().currentConversationId ?? activeConversationId,
        answerRequestId: submittedAnswer?.requestId ?? null,
      };
      setIsStopping(true);
    };
    if (submittedAnswer !== null) {
      requestSocketStop();
      return;
    }
    const followedConversation = followingRef.current;
    if (followedConversation !== null && answeringQuestionRef.current === null) {
      const turnId = followedTurnIdRef.current;
      if (turnId !== undefined) {
        if (
          !sendMessage({ type: "stop", conversation_id: followedConversation, turn_id: turnId })
        ) {
          toast.error(t("stopNotSent"));
          return;
        }
        stoppingRef.current = { kind: "attached", conversationId: followedConversation, turnId };
        setIsStopping(true);
        return;
      }
      if (!sendMessage({ type: "unfollow" })) {
        toast.error(t("stopFollowingNotSent"));
        return;
      }
      setFollowing(null);
      endTurnLocally();
      return;
    }
    const parked = parkedQuestion ?? pendingApproval ?? cancellableParked;
    if (parked) {
      const conversation = activeConversationId;
      const tenant = queueBelongsTo.current;
      const account = useAuthStore.getState().user?.id;
      const ticket = { kind: "parked" } as const;
      stoppingRef.current = ticket;
      setIsStopping(true);
      const stillHere = () =>
        stoppingRef.current === ticket &&
        panelsBelongTo.current === conversation &&
        queueBelongsTo.current === tenant &&
        useAuthStore.getState().user?.id === account;
      const dismiss = () => {
        queryClient.setQueryData(qk.runs.canStop(tenantId, stopAccountId, parked.runId), false);
        void queryClient.invalidateQueries({ queryKey: qk.conversations.waitingQuestions() });
        if (parkedQuestion?.runId === parked.runId) {
          setParkedQuestion(null);
          parkedQuestionRunRef.current = null;
          setPendingQuestions(null);
        }
        setPendingApproval((current) => (current?.runId === parked.runId ? null : current));
        forgetWaiting(parked.runId);
      };
      void (async () => {
        try {
          const settled = await apiClient.post<string | null>(`/runs/${parked.runId}/cancel`);
          if (!stillHere()) return;
          if (
            chatApi
              .getState()
              .messages.some(
                (message) =>
                  message.runId === parked.runId && message.id === delegationMessageIdRef.current,
              )
          ) {
            setDelegations((current) =>
              resolveAwaitingOnResume(closeOpenDelegations(current), "cancelled"),
            );
          }
          if (settled === null) {
            dismiss();
            onTurnInterrupted?.();
            return;
          }
          for (const message of chatApi.getState().messages) {
            if (message.runId !== parked.runId) continue;
            for (const call of message.toolCalls ?? []) {
              if (call.status === "awaiting_answer" || call.status === "awaiting_approval") {
                updateToolCallPart(message.id, call.id, {
                  status: "completed",
                  result: settled,
                });
              }
            }
            updateMessage(message.id, (current) => ({
              ...current,
              wasStopped: true,
              isStreaming: false,
            }));
          }
          dismiss();
        } catch (error) {
          if (!stillHere()) return;
          if (
            error instanceof ApiError &&
            error.status === 400 &&
            error.details?.run_id === parked.runId &&
            typeof error.details.status === "string"
          ) {
            dismiss();
            onTurnInterrupted?.();
          }
          toast.error(getErrorMessage(error, tErrors));
        } finally {
          if (stoppingRef.current === ticket) {
            stoppingRef.current = null;
            setIsStopping(false);
          }
        }
      })();
      return;
    }
    requestSocketStop();
  }, [
    conversationApi,
    forgetWaiting,
    sendMessage,
    endTurnLocally,
    parkedQuestion,
    cancellableParked,
    queryClient,
    tenantId,
    stopAccountId,
    pendingApproval,
    activeConversationId,
    chatApi,
    updateToolCallPart,
    updateMessage,
    t,
    tErrors,
    onTurnInterrupted,
    pauseQueued,
    setFollowing,
  ]);

  // A transcript read cannot restore unsaved steps. Ask for the live trace again,
  // or bring the socket back now so the normal attach effect can do it.
  const recheckTurn = useCallback(() => {
    if (!activeConversationId || processingRef.current || !hasAccessToken) return;
    if (!isConnected) connect();
    else sendMessage({ type: "attach", conversation_id: activeConversationId });
  }, [activeConversationId, hasAccessToken, isConnected, connect, sendMessage]);

  const acknowledgeDetachedTurn = useCallback(() => {
    setDetachedThreads((threads) => {
      if (!threads.has(activeConversationId)) return threads;
      const next = new Set(threads);
      next.delete(activeConversationId);
      return next;
    });
    setLeftRunning((threads) => withoutThread(threads, activeConversationId));
  }, [activeConversationId]);

  // Leaving a conversation whose agent is still answering - a new chat, or
  // another thread. The server serves one turn per socket and drops a message
  // that arrives during it, so the turn being left used to hold this client:
  // what was typed in the new chat sat in the queue behind an answer that belongs
  // somewhere else. The turn is let go instead - ended here, its socket swapped
  // for a fresh one, which is what lets the server finish it on its own and save
  // it to the conversation it was asked in. Coming back there says so until the
  // answer is in the transcript.
  //
  // Not on the first turn of a new chat being told its id (`previous` null):
  // that is the same conversation getting a name, not a different one opening.
  const turnBelongsTo = useRef(activeConversationId);
  useLayoutEffect(() => {
    const previous = turnBelongsTo.current;
    turnBelongsTo.current = activeConversationId;
    if (previous === null || previous === activeConversationId || !isProcessing) return;
    settleAttachedStop();
    setFollowing(null);
    if (isConnected && attachedRef.current === previous) {
      sendMessage({ type: "attach", conversation_id: null });
      attachedRef.current = null;
    }
    // Before the working mark's own cleanup, which runs after layout effects:
    // the thread left is still being answered, whatever this tab does next.
    handOffWorking(previous);
    endTurnLocally();
    retryingRef.current = false;
    sessionReadyRef.current = true;
    setSessionReady(true);
    // The old socket closes without a word, and with it the room's answer to these.
    for (const post of roomPendingRef.current.values()) post.stranded = true;
    reopen();
    setLeftRunning((threads) => new Set(threads).add(previous));
  }, [
    activeConversationId,
    isProcessing,
    isConnected,
    sendMessage,
    endTurnLocally,
    reopen,
    handOffWorking,
    settleAttachedStop,
    setFollowing,
  ]);

  // The answer that was left behind has landed - the transcript, re-read on
  // coming back, ends with it - so there is nothing still coming to talk about.
  const lastMessage = messages.at(-1);
  if (leftTurnPending && lastMessage?.role === "assistant" && !lastMessage.isStreaming) {
    setLeftRunning((threads) => withoutThread(threads, activeConversationId));
  }

  // A socket that dropped mid-answer, and came back.
  //
  // Nothing else notices. Every frame that ends a turn arrives on the socket, so
  // a drop ends nothing at all: `isProcessing` stayed true and the composer spun
  // until somebody reloaded the page - which used to be the same act that
  // destroyed the answer they were reaching for, because the server cancelled
  // the turn when the socket went. It no longer does, so the turn is still being
  // written and the transcript is where it lands: stop narrating a stream that is
  // not arriving, and ask for a re-read.
  //
  // Deliberately does NOT hand the composer straight back - `interrupted` holds
  // the queue - because the turn is still running under a socket this client no
  // longer has.
  //
  // The notice is drawn on the way *down*, not on the way back up. Acting only
  // on the return left a reader whose connectivity never comes back with the
  // screen this was written to remove - no notice, no ending, a composer that
  // spins. The server can finish the turn offline, or have received a Stop
  // request just before the connection dropped.
  //
  // The re-read is the half that needs the socket, and it is the only thing the
  // return still does - for the conversation the drop happened in, which is not
  // necessarily the one on screen by then.
  const wasConnected = useRef(isConnected);
  const missedRoomRef = useRef<string | null>(null);
  useEffect(() => {
    const dropped = wasConnected.current && !isConnected;
    const returned = !wasConnected.current && isConnected;
    wasConnected.current = isConnected;
    if (returned) {
      stoppedMessageIdRef.current = null;
      stopConfirmedRef.current = false;
      sessionReadyRef.current = true;
      setSessionReady(true);
    }
    const answerWasPending = pendingRunAnswerRef.current !== null;
    if (dropped) {
      retryingRef.current = false;
      settleSocketStop(false);
      if (settleAttachedStop()) toast.error(t("stopUnconfirmed"));
      abandonRunAnswer();
      setFollowing(null);
    }
    if (dropped && (isProcessing || !sessionReadyRef.current || answerWasPending)) {
      const thread = { id: activeConversationId };
      interruptedRef.current = thread;
      interruptedForRef.current = thread;
      // The half-written answer will never be renamed: its `message_saved` was
      // due on this socket. Marked, so the transcript's saved row replaces it
      // when the turn lands, and a replay of the turn replaces it on attachment.
      droppedPromptRef.current =
        chatApi.getState().messages.findLast((message) => message.role === "user")?.id ?? null;
      if (currentMessageIdRef.current) {
        updateMessage(currentMessageIdRef.current, (message) =>
          message.isTemporaryId ? { ...message, socketDropped: true } : message,
        );
      }
      endTurnLocally(true);
      setInterruptedFor(thread);
      // The baseline the effect below watches: the saved answers the thread had
      // when its socket went. The half-written one is not among them - it is
      // replaced, not joined, by the saved row it becomes.
      const saved = chatApi
        .getState()
        .messages.filter(
          (message) =>
            message.role === "assistant" && !message.isStreaming && !message.isTemporaryId,
        );
      finishedWhenInterrupted.current = saved.length;
      savedBeforeDropRef.current = new Set(saved.map((message) => message.id));
    }
    if (dropped && inRoom) missedRoomRef.current = activeConversationId;
    const thread = interruptedRef.current;
    if (!returned) return;
    // What people wrote in a room meanwhile arrived on no socket.
    const missed = missedRoomRef.current !== null && missedRoomRef.current === activeConversationId;
    missedRoomRef.current = null;
    interruptedRef.current = null;
    if (missed || (thread !== null && thread.id === activeConversationId)) onTurnInterrupted?.();
  }, [
    isConnected,
    isProcessing,
    inRoom,
    activeConversationId,
    endTurnLocally,
    onTurnInterrupted,
    chatApi,
    abandonRunAnswer,
    settleAttachedStop,
    settleSocketStop,
    setFollowing,
    t,
    updateMessage,
  ]);

  // Coming back to the chat with a turn still drawn as streaming. The store
  // outlives the page; the socket and this hook do not, so the turn left behind
  // has nothing that will ever end it here - its timer ran on, and a question it
  // parked on never came back as a card, because the restore below looks for a
  // step the transcript marks as waiting. The transcript is where the turn went:
  // finished, or parked on a question or an approval, which it brings back.
  // Once, on mount - a turn streaming on this hook's own socket is not left behind.
  const leftBehindChecked = useRef(false);
  useEffect(() => {
    if (leftBehindChecked.current) return;
    leftBehindChecked.current = true;
    if (chatApi.getState().messages.some((message) => message.isStreaming)) {
      onTurnInterrupted?.();
    }
  }, [chatApi, onTurnInterrupted]);

  // Opening a conversation - or this socket coming back - asks to follow the turn
  // being written in it, if one is. The server answers with `turn_attached` and
  // the turn so far, or with nothing when no turn is running there. Not while this
  // tab is writing a turn itself: that one already streams here.
  //
  // Once its transcript is here, not before: the transcript replaces what the chat
  // holds when it lands, and a turn already drawn from the frames would go with it.
  // A new chat has none to wait for, and says so at once: the socket leaves the
  // room it was in, which otherwise went on counting this person there and sending
  // them its turns.
  const transcriptHere =
    activeConversationId !== null &&
    (messages.at(-1)?.conversationId === activeConversationId ||
      (inRoom &&
        currentConversationIdFromStore === activeConversationId &&
        !loadingTranscript &&
        !transcriptError &&
        messages.length === 0));
  useEffect(() => {
    if (!isConnected || processingRef.current) return;
    if (activeConversationId === null ? attachedRef.current === null : !transcriptHere) return;
    attachedRef.current = activeConversationId;
    sendMessage({ type: "attach", conversation_id: activeConversationId });
  }, [isConnected, transcriptHere, activeConversationId, sendMessage]);

  // Nobody types forever: an entry goes when its time is up, without waiting for
  // a frame to say so - the last keystroke is the last thing anybody hears.
  useEffect(() => {
    if (typing.length === 0) return;
    const next = Math.min(...typing.map((entry) => entry.until));
    const timer = setTimeout(
      () => setTyping((list) => list.filter((entry) => entry.until > Date.now())),
      Math.max(next - Date.now(), 0),
    );
    return () => clearTimeout(timer);
  }, [typing]);

  // Tell the room this person is writing - at most every few seconds, and only
  // when somebody else has the chat open to be told.
  const othersPresent =
    present !== undefined &&
    present.conversationId === activeConversationId &&
    present.people.length > 1;
  const notifyTyping = useCallback(
    (threadId?: string) => {
      if (!isConnected || !othersPresent) return;
      const now = Date.now();
      if (now - typingSentAt.current < TYPING_EVERY_MS) return;
      typingSentAt.current = now;
      sendMessage({ type: "typing", ...(threadId && { thread_id: threadId }) });
    },
    [isConnected, othersPresent, sendMessage],
  );

  // Human room posts can pass a waiting turn, just as a new post can
  // while connected. Keep their order and the order of agent turns.
  //
  // An interruption holds all agent turns, even after switching away from
  // that thread (#1775). Only allow posts in the same room past it. A
  // refusal or missing confirmation still holds every message behind it.
  useEffect(() => {
    if (!outboxReady || !isConnected) return;
    if (interruptedFor !== null && (!inRoom || interruptedFor.id !== activeConversationId)) return;
    const nextToSend = (busy: boolean, ready: boolean) => {
      const queue = messageQueueRef.current;
      if (queue.some((message) => message.paused)) return;
      const waiting =
        interruptedFor !== null ||
        busy ||
        !ready ||
        decidingApprovalRef.current !== null ||
        answeringQuestionRef.current !== null ||
        parkedQuestionRunRef.current !== null ||
        liveQuestionRef.current ||
        liveQuestionSubmission.current !== null ||
        stoppingRef.current !== null;
      for (const message of queue) {
        if (deliveryHeld(message)) return;
        if (!waiting || (inRoomRef.current && humanRoomPost(message))) return message;
      }
    };
    const next = nextToSend(isProcessing, sessionReady);
    if (!next) return;
    const account = useAuthStore.getState().user?.id;
    const organization = useOrgStore.getState().activeOrgId;
    const conversation = conversationApi.getState().currentConversationId;
    const timer = setTimeout(() => {
      queuedSendTimer.current = null;
      if (
        account !== useAuthStore.getState().user?.id ||
        organization !== useOrgStore.getState().activeOrgId ||
        conversation !== conversationApi.getState().currentConversationId ||
        interruptedForRef.current !== interruptedFor ||
        nextToSend(processingRef.current, sessionReadyRef.current) !== next
      )
        return;
      setQueue(messageQueueRef.current.filter((item) => item !== next));
      const bubbleId = doSend(
        next.content,
        next.fileIds,
        next.files,
        next.mentions,
        next.agentId,
        next.retryOf,
        next.thread,
        next.id,
        next.replyTo ?? null,
      );
      // A room opens the thread of a question asked from its main view, sent now or later.
      if (inRoomRef.current && !next.thread && !humanRoomPost(next)) setSentTurnId(bubbleId);
      // A room's message is tracked by its own pending entry; a question to an agent is a turn.
      if (!inRoomRef.current || !humanRoomPost(next))
        unconfirmedRef.current = { message: next, bubbleId };
    }, 100);
    queuedSendTimer.current = timer;
    return () => {
      clearTimeout(timer);
      if (queuedSendTimer.current === timer) queuedSendTimer.current = null;
    };
  }, [
    isProcessing,
    isConnected,
    sessionReady,
    interruptedFor,
    doSend,
    queuedMessages,
    pendingQuestions,
    setQueue,
    drainTick,
    outboxReady,
    inRoom,
    tenantId,
    queueAccountId,
    activeConversationId,
    conversationApi,
  ]);

  // The interrupted turn's answer landing is the only thing that actually
  // resolves it, and the transcript is where it lands - not the socket this
  // client no longer has. So the count of finished answers in the thread is the
  // signal: a re-read that brings one back clears the notice and releases the
  // queue, rather than leaving a reader told an answer is still coming while
  // they are looking at it (#1775).
  //
  // Counted rather than matched on an id: the turn was interrupted before it
  // had one, and the count is the same question asked in a way this client can
  // answer. Saved answers only: counting the half-written bubble the drop left
  // made a baseline that the saved answer replacing it could never pass.
  const finishedTurns = savedAnswers(messages);
  useEffect(() => {
    const thread = interruptedForRef.current;
    // Only for the thread it happened in: `messages` is replaced wholesale on a
    // switch, so a busier thread would otherwise read as this one's answer.
    if (thread === null || thread.id !== activeConversationId) return;
    const prompt = messages.find((message) => message.id === droppedPromptRef.current);
    const run = prompt?.runId;
    if (prompt?.runFailed) {
      pauseQueued();
    } else if (
      finishedTurns <= finishedWhenInterrupted.current ||
      (run &&
        !messages.some(
          (message) =>
            message.role === "assistant" &&
            !message.isStreaming &&
            !message.isTemporaryId &&
            message.runId === run &&
            !savedBeforeDropRef.current.has(message.id),
        ))
    )
      return;
    interruptedForRef.current = null;
    droppedPromptRef.current = null;
    setInterruptedFor(null);
  }, [finishedTurns, activeConversationId, messages, pauseQueued]);

  const displayedDelegations = useMemo(
    () =>
      resumingDelegations.size === 0
        ? delegations
        : delegations.map((delegation) =>
            resumingDelegations.has(delegation.taskId) && delegation.status === "awaiting_approval"
              ? { ...delegation, status: "running" as const }
              : delegation,
          ),
    [delegations, resumingDelegations],
  );

  const desktopTurnState = pendingQuestions?.length
    ? "question"
    : pendingApproval
      ? "approval"
      : isProcessing
        ? "running"
        : null;
  useDesktopLiveTurn(activeConversationId, desktopTurnState, () => followingRef.current === null);
  useDesktopRunControl(
    activeConversationId,
    desktopTurnState !== null,
    () => followingRef.current !== null,
    stopGeneration,
  );

  // The live turn's cost, and only while it still belongs to the conversation on
  // screen. A value from the thread somebody just left is not a value about this one.
  const onThisConversation =
    liveUsage !== null && liveUsage.conversationId === activeConversationId;

  // How a drawing rendered in this tab, for the `draw` call still waiting on it:
  // the model hears a script error while it can still fix it (#2171).
  const reportVisual = useCallback(
    (toolCallId: string, errors: string[]) => {
      sendMessage({ type: "visual_report", tool_call_id: toolCallId, errors });
    },
    [sendMessage],
  );

  return {
    messages,
    /** Who has this conversation open, the reader included; empty until the room says. */
    present:
      present !== undefined && present.conversationId === activeConversationId
        ? present.people
        : [],
    /** Who else is writing a message in this conversation right now. */
    typing: typing
      .filter((entry) => entry.conversationId === activeConversationId && !entry.threadId)
      .map((entry) => entry.person),
    typingInThread: (root: string) =>
      typing
        .filter((entry) => entry.conversationId === activeConversationId && entry.threadId === root)
        .map((entry) => entry.person),
    /** The reader typed: says so to the room, throttled. */
    notifyTyping,
    isConnected,
    isProcessing,
    isStopping,
    isFollowingOtherTurn:
      isProcessing &&
      followed !== null &&
      followed.conversation === activeConversationId &&
      !followed.owned &&
      !submittingQuestions,
    canSteer: isProcessing && isConnected && followed === null,
    canStopParked: cancellableParked !== null,
    compacting,
    compactionImpossible,
    /** Whether the run's sandbox is still being opened - see `SandboxPreparingNotice`. */
    sandboxPreparing,
    /** A turn whose socket went away. The answer is still being written; see `onTurnInterrupted`. */
    interrupted,
    /**
     * A turn whose socket went away that the reader decided not to wait for.
     *
     * Its answer is still coming and will land in the transcript after the
     * question asked in the meantime. The notice is the only thing that says so.
     */
    detachedTurnPending,
    /** A turn the reader left running in this conversation, still on its way here. */
    leftTurnPending,
    /** The reader has gone to look for that answer; stop saying it is coming. */
    acknowledgeDetachedTurn,
    recheckTurn,
    /** The agent's personal MCP services this person cannot reach, for the turn on screen. */
    personalGaps,
    lastUsage: onThisConversation ? liveUsage.usage : null,
    /** The turn's delegations, in the order they started. See `DelegationPanels`. */
    delegations: displayedDelegations,
    /** The turn's browses, in the order they started. See `BrowserPanel`. */
    browses,
    workspaceActivity,
    connect,
    disconnect,
    sendMessage: sendChatMessage,
    /** Tell the running turn how one of its drawings rendered. */
    reportVisual,
    stopGeneration,
    clearMessages,
    queuedMessages,
    sentTurnId,
    cancelQueued,
    retryQueued,
    resumeQueued,
    sendQueuedNow,
    moveQueued,
    clearQueued,
    /** Corrections sent into the running turn that have not reached the model yet. */
    steers,
    /** Questions asked beside the running turn, with their answers as they come. */
    setModelProfile: (profileId: string | null) => {
      modelProfileRef.current = profileId;
    },
    setApprovalMode: (mode: ApprovalMode) => {
      approvalModeRef.current = mode;
    },
    pendingApproval,
    /** A room's answered calls by run, and who answered them (#3902). */
    roomDecisions,
    roomWaiting,
    continuingApproval,
    mayRememberApproval:
      canDecide &&
      controlOrgs?.find((org) => org.id === activeOrgId)?.chat_may_waive_approvals === true,
    sendResumeDecisions,
    pendingQuestions,
    submittingQuestions,
    questionTarget: pendingQuestions
      ? {
          id: parkedQuestion?.calls[0]?.toolCallId ?? liveQuestionTarget?.id ?? "question",
          messageId: parkedQuestion?.messageId ?? liveQuestionTarget?.messageId ?? null,
          toolCallIds:
            parkedQuestion?.calls.map((call) => call.toolCallId) ??
            liveQuestionTarget?.toolCallIds ??
            [],
        }
      : null,
    sendAskUserResponses,
    /** The service a paused run is waiting for the person to connect. See `ConnectAccountPrompt`. */
    pendingConnection,
    sendConnectionResponse,
    /** What a paused run asked the person's computer for. See `useComputerAccessOnUse`. */
    pendingComputerAccess,
    sendComputerAccessResponse,
  };
}
