"use client";

import { RoomsDisabled } from "@/components/rooms/rooms-disabled";
import { useRoomsEnabled } from "@/hooks/use-organizations";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { useWorkingStore } from "@/stores/working-store";

import { endedWithAnswer } from "@/lib/answer-mood";
import { onRemoteChange } from "@/lib/live-updates";
import type { Mentionable } from "@/types/mention";
import {
  useId,
  useEffect,
  useLayoutEffect,
  useEffectEvent,
  useRef,
  useCallback,
  useMemo,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { Bot, Gauge, MessagesSquare, PhoneCall, SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";
import { AiConsentGate, useAiConsentGuard, useAiConsentRequired } from "./ai-consent-gate";
import type { ChatMessageFile, ChatPerson, MessageReply, RoomThread } from "@/types";
import type { UnreachedPerson } from "@/types/chat";
import { forgetRoomQuotes } from "@/lib/room-removal";
import { roomRelay } from "@/lib/room-relay";
import { answering, roomAgents, roomLine, roomTurns, threadsOf } from "@/lib/room-threads";
import type { PublishedModel } from "@/types/agents";
import {
  useAgents,
  useChat,
  useConversationWorkspace,
  useModelProviders,
  useWorkflowChat,
  useWorkflows,
} from "@/hooks";
import { askedAgent, type ChatTesting, type SteerDraft } from "@/hooks/use-chat";
import { AgentPicker, isChattable, isRunnable } from "./agent-picker";
import { ChatApprovalSelector } from "./chat-approval-selector";
import {
  locksAskAll,
  useChatModelOverride,
  useSavedChatControls,
} from "@/hooks/use-saved-chat-controls";
import { ChatControls } from "./chat-controls";
import { blobLook } from "@/lib/avatar-blob";
import { useMainChat, useMinimalComposer } from "./main-chat-context";
import {
  useChatHomeOptions,
  useConsolePresentation,
} from "@/components/settings/console-experience-provider";
import { DEFAULT_CHAT_HOME } from "@/lib/console-experience-api";
import { ChatHomeInbox, ChatHomeInboxReserve, ChatHomeInboxSkeleton } from "./chat-home-inbox";
import { PersonalModelConnection } from "./personal-model-connection";
import { ActionSheetRow } from "@/components/ui/action-sheet";
import { ChatEmptyState } from "./chat-empty-state";
import { ChatRoomBar } from "./chat-room-bar";
import { RoomPreviewPreferences } from "./room-link-preview";
import { TypingIndicator } from "./typing-indicator";
import { usePeopleMentions } from "@/hooks/use-people-mentions";
import { useChatParticipants } from "@/hooks/use-chat-participants";
import { useProjectMentions } from "@/hooks/use-project-mentions";
import type { PageComment } from "./browser-comment";
import {
  ChatInput,
  type ComposerDraft,
  type IncomingFiles,
  type StopBrowserDictation,
  type ThreadDraft,
} from "./chat-input";
import { ComposerStatus } from "./composer-status";
import { OutcomeCards } from "./outcome-cards";
import {
  ChatProjectPanel,
  ChatProjectPicker,
  useChatProject,
  type ProjectDialog,
} from "./chat-project";
import { contextWindowDenominator } from "./context-window";
import {
  UsageMeter,
  UsageReadings,
  UsageRing,
  UsageSummary,
  useUsageReadings,
} from "./usage-meter";
import { ComposerModel } from "./chat-layout";
import { OpenConversationActions, useOpenConversationDialogs } from "./open-conversation-actions";
import { usePhoneChatBarSlot } from "./phone-chat-bar";
import { glideComposer } from "@/lib/send-motion";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { conversationApps } from "./chat-apps";
import { ChatAppPanel } from "./chat-app-panel";
import { AttachmentLightbox } from "./attachment-lightbox";
import { useWaitingCommandState, WaitingCommandContext } from "./waiting-command";
import { WorkspaceFiles } from "./workspace-files";
import { FilePreviewDialog } from "./file-preview-dialog";
import type { WorkspaceActivity } from "@/lib/workspace-activity";
import { localDesktopDisconnect, type Browse } from "@/lib/browse";
import { BrowserPanelAutoOpen, LiveBrowsesProvider } from "./browser-card";
import { CurrentBrowserAdmissionProvider } from "./current-browser-admission";
import { ConversationVisualsProvider } from "./visual-panel";
import { ChatOverview } from "./chat-overview";
import {
  ChatWorkspaceProvider,
  useRequiredChatWorkspace,
  VisualWorkspaceSlot,
} from "./chat-workspace-context";
import { BrowserPanel } from "./browser-panel";
import { ConversationEnvironments } from "./conversation-environments";
import { useWorkOnStore } from "@/stores/work-on-store";
import type { WorkspaceEnvironment } from "./chat-workspace-context";
import type { EnvironmentExecutionTarget } from "@/lib/conversation-environments-api";
import { SourcesPanel } from "./sources-panel";
import { conversationVisuals } from "./chat-visuals";
import { ChatVisualsPanel } from "./chat-visuals-panel";
import { useConversationSources } from "./use-conversation-sources";
import type { ComposerCall } from "./composer-sheet";
import { pathInCurrentLocale } from "@/lib/locale-routing";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { AnswerReader, ReaderContext, supportsReader, type Reader } from "./answer-reader";
import { TurnList, useChatTurns, withMissingTurn } from "./message-list";
import { RoomThreadPanel } from "./room-thread-panel";
import { RoomCatchUp } from "@/components/rooms/room-catch-up";
import { RoomHeader } from "@/components/rooms/room-header";
import { RoomIntro } from "@/components/rooms/room-intro";
import { RoomKeepsLine } from "@/components/rooms/room-keeps";
import { RoomKeepsRows } from "@/components/rooms/room-keeps";
import { RoomKeepsPanel } from "@/components/rooms/room-keeps-panel";
import { useRoomMessageActions } from "@/components/rooms/use-room-message-actions";
import { RoomMentionInvite } from "@/components/rooms/room-mention-invite";
import { RoomWorkBar } from "@/components/rooms/room-work-bar";
import { useRoomPeople, useRooms } from "@/hooks/use-rooms";
import { useFirstUnread, useReadWhenSeen } from "@/hooks/use-room-reading";
import { ReadersDialog } from "@/components/rooms/read-by";
import { RoomCallPanel } from "@/components/rooms/room-call-panel";
import { RoomApproval } from "./room-approval";
import { RoomThreadsContext, roomThread, type RoomThreads } from "./room-threads";
import { ApprovalDock } from "./approval-dock";
import { TurnRail } from "./turn-rail";
import { JumpToLatest } from "./jump-to-latest";
import { DelegationPanels } from "./delegation-panel";
import { LocalAccessDialog } from "./local-access-dialog";
import { MentionShareDialog } from "./mention-share-dialog";
import { useComputerAccessOnUse, useLocalAccessGate } from "@/hooks/use-local-access-gate";
import { CompactionNotice } from "./compaction-notice";
import { ForkedFrom } from "./forked-from";
import { ConversationAccessNotice } from "./conversation-access-notice";
import { useConversationAccess, useSharedConversation } from "@/hooks/use-conversation-shares";
import { SandboxPreparingNotice } from "./sandbox-preparing-notice";
import { InterruptedNotice } from "./interrupted-notice";
import { ConnectAccountPrompt } from "./connect-account-prompt";
import { ConnectServicesCard } from "./connect-services-card";
import { PendingMessages } from "./pending-messages";
import { PlanStrip } from "./plan-strip";
import { QuestionInteractionContext, type QuestionInteraction } from "./question-interaction";
import type {
  PendingApproval,
  RoomDecision,
  AskUserQuestion,
  ActionRequest,
  AskUserAnswer,
  ChatMessage,
  Compaction,
  ConnectionRequest,
  PersonalServiceGap,
  Conversation,
  ConversationCost,
  ConversationForkOrigin,
  Decision,
  Delegation,
  TurnUsage,
} from "@/types";
import { accountName, namedAccount } from "@/lib/channel-account";
import { conversationMessageToChatMessage } from "@/lib/conversation-to-chat";
import { latestUsage } from "@/lib/message-usage";
import { dockedPlan } from "@/lib/plan-state";
import {
  useAgentSelectionStore,
  useAuthStore,
  useChatStore,
  useConversationStore,
  useFilePreviewStore,
  useOrgStore,
} from "@/stores";
import { useLiveCallStore } from "@/stores/live-call-store";
import { useInChatScope, useRoomPage } from "@/stores/chat-scope-context";
import { useComposerIntentStore } from "@/stores/composer-intent-store";
import { cn } from "@/lib/utils";
import { useConversations } from "@/hooks";
import { useMounted } from "@/hooks/use-mounted";
import { useOnline } from "@/hooks/use-online";
import { offlineAvailable } from "@/lib/offline/device-cache";
import { useSlashCommands } from "@/hooks";
import { useChatViewport } from "@/hooks/use-chat-viewport";
import { useTurnRecovery } from "@/hooks/use-turn-recovery";
import { useLinkedMessage } from "@/hooks/use-linked-message";
import { useFocusAfterCall } from "@/hooks/use-focus-after-call";
import { useAgentDictation } from "@/hooks/use-agent-dictation";
import { usePermissions, useVoiceReadiness, useVoiceSession, type VoiceSession } from "@/hooks";
import { useQueryClient } from "@tanstack/react-query";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { fadeIn, turnChat } from "@/lib/page-swap";
import { Perm } from "@/types/permissions";
import { BrowserDictationPill, DictationPill } from "./dictation-bar";
import { dictationHint, DictationStrip } from "./dictation-strip";
import { useAudioLevel } from "@/hooks/use-audio-level";
import { AGENT_CALLS_ANCHOR, AGENT_DICTATION_ANCHOR } from "@/components/agents/voice-card";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { FloatingPill } from "@/components/voice/floating-pill";
import { MessageItem } from "./message-item";
import { NextSteps, nextStepsOf } from "./next-steps";
import { VoiceCallButton } from "@/components/voice/voice-call-button";
import { voiceFailureHint } from "@/components/voice/voice-call-strip";
import {
  callActive,
  useVoiceCallHint,
  showVoiceApproval,
  VoiceCallBar,
  VoiceCallFeed,
} from "@/components/voice/voice-call-view";
import type { VoiceTransport } from "@/types/voice";

/** How many of the last messages say how far a room was read: they may arrive out of order. */
const READ_THROUGH = 20;

/** A prompt to send for the reader, once - the AI Architect widget's bubbles. */
export interface ChatPrompt {
  /** Distinguishes two sends of the same words. */
  id: number;
  text: string;
  /** Files uploaded already, sent with the words. */
  files?: ChatMessageFile[];
}

interface ChatContainerProps {
  /** Upgrade old room links opened on the personal chat page. */
  redirectRooms?: boolean;
  composerDraft?: ComposerDraft;
  /** Keep the welcome screen out of a saved conversation's initial load. */
  requestedConversationId?: string | null;
  requestedMessageId?: string | null;
  /** A saved question opened from Inbox. */
  requestedQuestionRunId?: string | null;
  /** Sent as soon as the socket is up, once per `id` (#2063). */
  prompt?: ChatPrompt | null;
  /** What an empty conversation shows instead of the generic suggestions. */
  emptyState?: (onPick: (prompt: string) => void) => React.ReactNode;
  /** What the caller offers right above the composer, under the last answer. */
  aboveComposer?: React.ReactNode;
  /** The conversation is with one agent, chosen by the caller: no agent picker. */
  agentFixed?: boolean;
  /** Files to attach to the next message, handed in from outside (#2063). */
  incomingFiles?: IncomingFiles | null;
  /** The Builder's test panel: what answers, and that every turn is a test (#2074). */
  testing?: ChatTesting;
  /** The console page behind a chat drawn over it, sent as context with each turn (#3904). */
  page?: string | null;
  /** Questions kept to ask again after each change, pinned from the conversation (#2075). */
  pins?: PinnedPrompts;
  /**
   * Hold what is sent until this turns false: the test panel's draft is still
   * saving, and a draft test runs what is stored, not what is on the screen.
   */
  holdSending?: boolean;
}

/** When to read a finished turn's transcript again while its answer is not yet
 *  written: at once, then backing off, about fifteen seconds in all. */
const ANSWER_REREADS_MS = [0, 500, 1000, 2000, 4000, 8000];

/** The test panel's pinned questions, and how one is pinned or taken off. */
export interface PinnedPrompts {
  pinned: readonly string[];
  toggle: (prompt: string) => void;
}

export function ChatContainer({
  redirectRooms = false,
  composerDraft,
  requestedConversationId = null,
  requestedMessageId = null,
  requestedQuestionRunId = null,
  prompt = null,
  emptyState,
  aboveComposer,
  agentFixed = false,
  incomingFiles = null,
  testing,
  page = null,
  pins,
  holdSending = false,
}: ChatContainerProps = {}) {
  // What another app shared with the phone app (#2097): held here once the
  // store hands it over, so leaving the chat and coming back does not attach
  // it twice. A caller's own files win.
  const roomPage = useRoomPage();
  const shared = useComposerIntentStore((state) => (roomPage ? null : state.shared));
  const clearShared = useComposerIntentStore((state) => state.clearShared);
  const [sharedHere, setSharedHere] = useState<IncomingFiles | null>(null);
  if (shared !== null && shared !== sharedHere) setSharedHere(shared);
  useEffect(() => {
    if (shared !== null) clearShared();
  }, [shared, clearShared]);
  const {
    currentConversationId,
    createdConversationId,
    currentMessages,
    currentCost,
    isLoading: isConversationLoading,
  } = useConversationStore();
  const rereadMessages = useChatStore((state) => state.rereadMessages);
  const chatApi = useChatStore.useApi();
  const conversationApi = useConversationStore.useApi();
  const router = useConsoleRouter();
  // The model the picker holds (or the member-setup default). The gauge divides
  // by the tighter of that model's window and the explicit compaction override.
  const { modelProfileId } = useSavedChatControls();
  const { can } = usePermissions();
  const { agents, isLoading: agentsLoading } = useAgents({ includeArchived: true });
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const selectedAgent = agents.find((agent) => agent.id === selectedAgentId);
  const askAllLocked = locksAskAll(selectedAgent);
  const agentModel = selectedAgent?.published_model ?? null;
  const { profiles } = useModelProviders();
  const effectiveProfileId = useChatModelOverride(
    selectedAgent,
    can(Perm.modelsManage),
    modelProfileId,
    profiles,
  );
  const contextWindow =
    effectiveProfileId === null
      ? (selectedAgent?.context_window_tokens ?? null)
      : contextWindowDenominator(
          profiles.find((profile) => profile.id === effectiveProfileId)?.context_length ?? null,
          selectedAgent?.compaction_window_override ?? null,
        );
  const agentCapabilities = selectedAgent?.published_capabilities ?? null;
  // Deliberately unfiltered, which is what calling this with no arguments
  // means. The sidebar's copy of this list is narrowed by whatever is in its
  // search box, and reading the two facts below off *that* would flip the
  // composer to writable the moment somebody typed a search that excluded the
  // thread they have open.
  const {
    conversations,
    fetchConversations,
    refreshConversations,
    selectConversation,
    createConversation,
    rereadConversation,
    hasEarlierMessages,
    isLoadingEarlier,
    loadEarlierMessages,
    markRead,
    forkConversation,
  } = useConversations();
  const linkedMessageId =
    requestedConversationId === currentConversationId ? requestedMessageId : null;
  const linked = currentMessages.find((message) => message.id === linkedMessageId);
  // A reply is shown in its thread, which opens only once the message it
  // started from is read too - and that one may be pages further back.
  const linkedRead =
    linked !== undefined &&
    (!linked.reply_to ||
      currentMessages.some((message) => message.id === linked.reply_to?.message_id));
  useLinkedMessage(
    linkedMessageId,
    currentMessages[0]?.id,
    linkedMessageId && hasEarlierMessages && !isLoadingEarlier && !linkedRead
      ? loadEarlierMessages
      : undefined,
  );
  const prevConversationIdRef = useRef<string | null | undefined>(undefined);
  const mainChat = useMainChat();
  const pendingProjectId = useConversationStore((state) => state.pendingProjectId);
  const localBrowser = useWorkOnStore((state) => state.browserFor(currentConversationId));
  const localDesktop = useWorkOnStore((state) => state.computerFor(currentConversationId));
  const environmentPanels = useMemo<readonly WorkspaceEnvironment[]>(
    () => [
      ...(agentCapabilities?.includes("browser_use") && !localBrowser ? ["browser" as const] : []),
      ...(localDesktop || agentCapabilities?.includes("computer_use") ? ["desktop" as const] : []),
    ],
    [agentCapabilities, localBrowser, localDesktop],
  );

  // Read access for non-owned threads even when channel participation lists them.
  const listed = conversations.find((conversation) => conversation.id === currentConversationId);
  const notListed = currentConversationId !== null && listed === undefined;
  const meId = useAuthStore((state) => state.user?.id);
  // The socket has confirmed creation. Read the new chat's metadata without
  // making the first turn wait for either metadata or the sidebar.
  const newlyCreated = notListed && createdConversationId === currentConversationId;
  const executionTarget = useWorkOnStore(
    (state) =>
      state.executionFor(currentConversationId, listed?.project_id ?? pendingProjectId) ?? "agent",
  );
  const needsAccess = currentConversationId !== null && (notListed || listed?.user_id !== meId);
  const access = useConversationAccess(currentConversationId, needsAccess);
  const accessKnown = newlyCreated || access.known;
  const openConversation = access.conversation ?? listed;
  const ownsOpenConversation =
    openConversation?.user_id != null && openConversation.user_id === meId;
  const sharedConversation = useSharedConversation(currentConversationId);
  const isArchived = listed?.is_archived ?? access.archived;
  const viewOnly = access.viewOnly;
  // A room's members write to each other, and no agent answers (#3902): its
  // messages go out as room messages, past the agent, workflow and folder choices.
  const inRoom = (access.conversation?.kind ?? listed?.kind) === "room";
  const roomsEnabled = useRoomsEnabled();
  // A chat that quotes a room needs Rooms as much as the room does.
  // Keep that requirement after a 404 from disabling Rooms clears access metadata.
  const knownRequiresRooms =
    inRoom || (access.conversation?.requires_rooms ?? listed?.requires_rooms) === true;
  const [rememberedRoomsChat, setRememberedRoomsChat] = useState<string | null>(null);
  if (
    currentConversationId !== null &&
    knownRequiresRooms &&
    rememberedRoomsChat !== currentConversationId
  ) {
    setRememberedRoomsChat(currentConversationId);
  }
  const requiresRooms =
    knownRequiresRooms ||
    (currentConversationId !== null && rememberedRoomsChat === currentConversationId);
  const roomDisabled = requiresRooms && !roomsEnabled;
  // Seen later, perhaps, than it was opened: by then only if it is still open.
  const readOpen = useCallback(
    (id: string) => {
      const open = conversationApi.getState();
      if (open.currentConversationId !== id) return;
      if (!accessKnown) return;
      if (!inRoom) return void markRead(id);
      // In a room, only what is on screen: another member's words may be on their way.
      const drawn = chatApi.getState().messages.slice(-READ_THROUGH);
      const seen = [
        ...open.currentMessages.slice(-READ_THROUGH).map((one) => one.id),
        ...drawn
          .filter((one) => (one.conversationId ?? id) === id && !one.isTemporaryId)
          .map((one) => one.persistedId ?? one.id),
      ];
      if (seen.length > 0) void markRead(id, seen);
    },
    [conversationApi, chatApi, accessKnown, inRoom, markRead],
  );
  const readWhenSeen = useReadWhenSeen(readOpen);
  // A room's owner may add who a message named, so only they are offered it.
  const { rooms: joinedRooms } = useRooms({ enabled: inRoom });
  const [absent, setAbsent] = useState<{ roomId: string; people: UnreachedPerson[] } | null>(null);
  const readOnly =
    isArchived ||
    viewOnly ||
    !accessKnown ||
    (roomPage && (!inRoom || currentConversationId !== requestedConversationId)) ||
    (redirectRooms && inRoom);
  useEffect(() => {
    if (!redirectRooms || !inRoom || !roomsEnabled || !currentConversationId) return;
    const url = new URL(window.location.href);
    const target = url.searchParams.get("id");
    if (target && target !== currentConversationId) return;
    url.searchParams.set("id", currentConversationId);
    router.replace(pathInCurrentLocale(url.pathname, ROUTES.ROOM) + url.search + url.hash);
    // A subsequent bare /chat must not resume a room or redirect back to it.
    conversationApi.getState().reset();
    chatApi.getState().clearMessages();
  }, [
    redirectRooms,
    inRoom,
    roomsEnabled,
    currentConversationId,
    router,
    conversationApi,
    chatApi,
  ]);
  // The one agent a conversation used, when it used exactly one. Recovered from the
  // conversation rather than the message, which is the only source history has left.
  const conversationAgents = [
    listed?.agents,
    sharedConversation?.agents,
    access.conversation?.agents,
  ].find((agents) => agents !== undefined && agents.length > 0);
  const soleAgentId = conversationAgents?.length === 1 ? conversationAgents[0]?.id : undefined;

  // Opening a thread addresses the composer to the agent it was had with - in a
  // thread several agents answered, the one that answered last. The selection
  // is global, so without this the next message in a Finance Analyst thread
  // went to whichever agent was last picked somewhere else. Once per thread, so
  // switching agents mid-conversation is not undone. Only this thread's rows are
  // read: the store still holds the previous thread's until the new one loads.
  const lastAnsweredBy = currentMessages.findLast(
    (message) =>
      message.conversation_id === currentConversationId &&
      message.role === "assistant" &&
      Boolean(message.agent_id),
  )?.agent_id;
  const threadAgentId = soleAgentId ?? lastAnsweredBy ?? undefined;
  const selectAgent = useAgentSelectionStore((state) => state.select);
  const addressedRef = useRef<string | null>(null);
  useEffect(() => {
    if (agentFixed || !currentConversationId || !threadAgentId) return;
    if (addressedRef.current === currentConversationId) return;
    addressedRef.current = currentConversationId;
    selectAgent(threadAgentId);
  }, [agentFixed, currentConversationId, threadAgentId, selectAgent]);

  // The open conversation is read: once when it is opened, and again when an
  // answer arrives while it is open and the next listing calls it unread. On
  // opening whether or not it was unread, because a read is also who has seen
  // it - a project chat lists its readers - and a teammate's chat is in nobody's
  // list but its owner's, so it never reads as unread to anyone else.
  const openIsUnread = listed?.unread === true || sharedConversation?.unread === true;
  const readOnOpen = useRef<string | null>(null);
  useEffect(() => {
    if (!currentConversationId) {
      readOnOpen.current = null;
      return;
    }
    // What it is, and in a room its messages, says how far it is read.
    if (!accessKnown || (inRoom && isConversationLoading)) return;
    if (!openIsUnread && readOnOpen.current === currentConversationId) return;
    readOnOpen.current = currentConversationId;
    readWhenSeen(currentConversationId);
  }, [
    currentConversationId,
    openIsUnread,
    accessKnown,
    inRoom,
    isConversationLoading,
    readWhenSeen,
  ]);

  const handleConversationListable = useCallback(() => {
    fetchConversations();
  }, [fetchConversations]);

  // The network back: what is on screen may be the copy kept on the device
  // (#2097), so the open conversation is read again from the server, in place.
  const online = useOnline();
  const wasOnline = useRef(online);
  useEffect(() => {
    const returned = online && !wasOnline.current;
    wasOnline.current = online;
    if (returned && currentConversationId) void rereadConversation(currentConversationId);
  }, [online, currentConversationId, rereadConversation]);

  // A voice call's turns are saved by the server as it goes (#54), so the
  // transcript is read again, in place, as each lands; a call that started a
  // conversation opens it. Whether this page has a call open is kept apart from
  // which conversation it is in: a call started in a new chat has none until the
  // server names one, and leaving it before then still hangs it up.
  const openCallRef = useRef<{ conversationId: string | null; agentId?: string } | null>(null);
  const handleVoiceConversation = useCallback(
    (id: string) => {
      const open = openCallRef.current;
      // The person left the call's conversation before the server named it.
      if (open === null) return;
      open.conversationId = id;
      void selectConversation(id);
      fetchConversations();
    },
    [selectConversation, fetchConversations],
  );
  const handleVoiceTurnSaved = useCallback(() => {
    const id = openCallRef.current?.conversationId ?? null;
    if (id !== null && conversationApi.getState().currentConversationId === id) {
      void rereadConversation(id);
    }
    void refreshConversations();
  }, [rereadConversation, refreshConversations, conversationApi]);
  const voice = useVoiceSession({
    onTurnSaved: handleVoiceTurnSaved,
    onConversation: handleVoiceConversation,
  });
  // What the phone app draws as a live activity while this page holds a call.
  const setLiveCall = useLiveCallStore((state) => state.set);
  const {
    phase,
    callId,
    runId: callRun,
    startedAt,
    conversationId: callConversation,
    questions,
  } = voice.call;
  useEffect(() => {
    const agentId = openCallRef.current?.agentId ?? null;
    const live = phase === "live" || phase === "reconnecting";
    setLiveCall(
      live && callId !== null && agentId !== null && startedAt !== null
        ? {
            callId,
            runId: callRun,
            agentId,
            conversationId: callConversation,
            startedAt,
            asking: questions !== null,
          }
        : null,
    );
  }, [phase, callId, callRun, startedAt, callConversation, questions, setLiveCall]);
  useEffect(() => () => setLiveCall(null), [setLiveCall]);
  const startCall = useCallback(
    (transport: VoiceTransport) => {
      if (selectedAgentId === null) return;
      openCallRef.current = { conversationId: currentConversationId, agentId: selectedAgentId };
      void voice.start({
        kind: "console",
        agentId: selectedAgentId,
        conversationId: currentConversationId,
        transport,
      });
    },
    [selectedAgentId, currentConversationId, voice],
  );
  // A call belongs to its conversation: opening another, or a new chat, hangs
  // it up, and an ended call's summary does not follow anybody elsewhere.
  const { end: endCall, dismiss: dismissCall } = voice;
  // A call that ended has spent minutes, and may have been refused for a key
  // or a setting that has changed since: the next button reads afresh.
  const queryClient = useQueryClient();
  const callPhase = voice.call.phase;
  useEffect(() => {
    if (callPhase === "ended") void queryClient.invalidateQueries({ queryKey: qk.voice.all() });
  }, [callPhase, queryClient]);
  useEffect(() => {
    const open = openCallRef.current;
    if (open === null || open.conversationId === currentConversationId) return;
    openCallRef.current = null;
    endCall();
    dismissCall();
  }, [currentConversationId, endCall, dismissCall]);

  // A listing fetched when the conversation was created cannot say who answered
  // in it, because at that moment nobody had: `agents` is derived from the turns
  // stored in the thread. Nothing else asked again, so the face of the agent you
  // are talking to arrived on the next full page load and not before.
  const handleTurnSaved = useCallback(() => {
    void refreshConversations();
  }, [refreshConversations]);

  useEffect(() => {
    let refresh: ReturnType<typeof setTimeout> | undefined;
    const unsubscribe = onRemoteChange((event) => {
      if (!currentConversationId || event.organization_id !== useOrgStore.getState().activeOrgId)
        return;
      const transcript = chatApi.getState().messages;
      const changedThread = event.resource === "conversation" && event.id === currentConversationId;
      const changedRun =
        event.resource === "run" &&
        event.id !== null &&
        transcript.some((message) => message.runId === event.id);
      if (!changedThread && !changedRun) return;
      // The live socket owns its current draft. Worker continuations and parked
      // runs arrive through persisted updates, not that foreground socket.
      if (transcript.some((message) => message.isStreaming)) return;
      clearTimeout(refresh);
      refresh = setTimeout(() => void rereadConversation(currentConversationId), 150);
    });
    return () => {
      unsubscribe();
      clearTimeout(refresh);
    };
  }, [currentConversationId, rereadConversation, chatApi]);

  // The socket went away mid-answer. The turn is still being written server-side
  // and the transcript is where it lands, so re-read it - once now, and again
  // whenever the reader presses the notice, because the turn finishes when it
  // finishes and there is nothing to be told about it.
  const handleTurnInterrupted = useCallback(() => {
    if (!currentConversationId) return;
    void rereadConversation(currentConversationId).then((read) => {
      if (read && inRoom) readWhenSeen(currentConversationId);
    });
  }, [currentConversationId, rereadConversation, inRoom, readWhenSeen]);

  const {
    messages,
    present,
    typing,
    notifyTyping,
    typingInThread,
    isConnected,
    isProcessing,
    isStopping,
    isFollowingOtherTurn,
    canSteer,
    canStopParked,
    compacting,
    compactionImpossible,
    sandboxPreparing,
    interrupted,
    detachedTurnPending,
    leftTurnPending,
    acknowledgeDetachedTurn,
    recheckTurn,
    personalGaps,
    lastUsage,
    delegations,
    browses,
    workspaceActivity,
    sendMessage: sendChatMessage,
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
    steers,
    setModelProfile,
    setApprovalMode,
    pendingApproval,
    roomDecisions,
    roomWaiting,
    mayRememberApproval,
    sendResumeDecisions,
    pendingQuestions,
    submittingQuestions,
    questionTarget,
    sendAskUserResponses,
    pendingConnection,
    sendConnectionResponse,
    pendingComputerAccess,
    sendComputerAccessResponse,
    reportVisual,
  } = useChat({
    conversationId: roomDisabled ? null : currentConversationId,
    askAllLocked,
    requestedQuestionRunId:
      currentConversationId === requestedConversationId ? requestedQuestionRunId : null,
    onConversationListable: handleConversationListable,
    onTurnSaved: handleTurnSaved,
    onTurnInterrupted: handleTurnInterrupted,
    testing,
    workspaceTarget: executionTarget,
    page,
    inRoom,
    conversationKnown: accessKnown && !roomDisabled,
    outboxReady: !readOnly && !roomDisabled,
    // A room is in nobody's chat list, so no listing calls it unread: a
    // teammate's message landing in the open room is read as it lands.
    onRoomMessageHeard: readWhenSeen,
    onMentionsUnreached: (conversationId, people) => {
      const owned = joinedRooms.find((room) => room.id === conversationId)?.my_role === "owner";
      if (!owned) return false;
      setAbsent({ roomId: conversationId, people });
      return true;
    },
  });
  // Only installed clients have a sealed outbox. In a tab, reloading
  // otherwise loses follow-ups that are waiting for an answer.
  const queueGuard = useId();
  useUnsavedChanges(queueGuard, {
    dirty: queuedMessages.length > 0 && !offlineAvailable(),
    discard: clearQueued,
  });
  // An agent that works on this computer is sent to with the folder this chat or
  // the agent was given; with none, it asks when it needs the files.
  // A room's post to its people reaches no model; one asking an agent does.
  const askInRoom = useAiConsentGuard(sendChatMessage);
  const sendMessage = useAiConsentGuard(
    useLocalAccessGate(sendChatMessage, selectedAgent, {
      selectedAgentId,
      metadataPending: agentsLoading,
      projectId: listed?.project_id,
    }),
  );
  useComputerAccessOnUse({
    pending: readOnly ? null : pendingComputerAccess,
    respond: sendComputerAccessResponse,
    agent:
      pendingComputerAccess?.agent_id === undefined
        ? selectedAgent
        : agents.find((agent) => agent.id === pendingComputerAccess.agent_id),
  });

  // A message addressed to a workflow goes to it instead of the agent: the
  // picker's choice, read from the same cached list the picker shows.
  const { workflows } = useWorkflows({ enabled: can(Perm.workflowsRun) });
  const selectedWorkflowId = useAgentSelectionStore((state) => state.selectedWorkflowId);
  const selectedWorkflow =
    workflows.find((workflow) => workflow.id === selectedWorkflowId && isChattable(workflow)) ??
    null;
  const workflowChat = useWorkflowChat({
    createConversation,
    onConversationCreated: handleConversationListable,
  });

  // An answer being written under a session this tab does not hold (#2108): the
  // question was asked, then the tab closed, the app quit or the page reloaded,
  // and the turn goes on on the server. The conversation list says a run is
  // still at work - it is re-read on every run event - and the transcript ends
  // with the question, so the turn is looked for and drawn as going on.
  const runningSince =
    conversations.find((conversation) => conversation.id === currentConversationId)
      ?.running_since ?? null;
  // Not while this tab holds a call: the call is that run, and its last spoken
  // turn is the caller's while the agent thinks - nobody left anything.
  const answeringElsewhere =
    runningSince !== null &&
    !isProcessing &&
    !callActive(voice) &&
    messages.at(-1)?.role === "user" &&
    !messages.at(-1)?.runFailed;
  // And fetch the answer when that run ends, rather than waiting for a reload:
  // the run's end clears `running_since`, and the transcript is where it landed.
  //
  // Read until it is there, not once. The run's terminal event is published when
  // its row commits, and the session writes the answer after that, so the first
  // read can come back ending in the question - and nothing else would ask again.
  const runningIn = useRef<{ id: string | null; running: boolean }>({ id: null, running: false });
  // The conversation whose run ended without writing an answer.
  const [lostIn, setLostIn] = useState<string | null>(null);
  const last = messages.at(-1);
  const answered = !!last?.runFailed || (last?.role === "assistant" && !last.socketDropped);
  const hasForegroundTurn = isProcessing || callActive(voice);
  useEffect(() => {
    if (!isProcessing || !runningSince || !currentConversationId) return;
    const working = useWorkingStore.getState();
    const finished = working.finishedAt[currentConversationId];
    if (finished && Date.parse(runningSince) <= Date.parse(finished)) return;
    // Both the sidebar and the transcript measure the same persisted run,
    // including when its stream resumes after a human decision.
    working.start(currentConversationId, runningSince);
  }, [isProcessing, runningSince, currentConversationId]);

  const answeredRef = useRef(answered);
  useEffect(() => {
    answeredRef.current = answered;
  }, [answered]);
  useEffect(() => {
    const was = runningIn.current;
    const running = runningSince !== null;
    runningIn.current = { id: currentConversationId, running };
    if (was.id !== currentConversationId || !was.running || running) return;
    if (currentConversationId === null || answeredRef.current || hasForegroundTurn) return;
    const id = currentConversationId;
    let waiting = true;
    void (async () => {
      for (const pause of ANSWER_REREADS_MS) {
        await new Promise((resolve) => setTimeout(resolve, pause));
        if (!waiting) return;
        // This is an update to the open thread, not a navigation. Selecting it
        // clears every message and briefly replaces the transcript with a loader.
        await rereadConversation(id);
        if (!waiting) return;
        const tail = conversationApi.getState().currentMessages.at(-1);
        if (tail?.role === "assistant" || tail?.run_status === "failed") return;
      }
      // The run ended and wrote nothing: its process died under it and the
      // stale-run sweep closed it. No answer is coming, so say that instead.
      if (waiting) setLostIn(id);
    })();
    return () => {
      waiting = false;
    };
  }, [runningSince, currentConversationId, rereadConversation, hasForegroundTurn, conversationApi]);
  // Until something else is asked or answered there: then the transcript no
  // longer ends with the question nobody answered.
  const unanswered = messages.at(-1);
  const lostQuestion =
    lostIn !== null &&
    lostIn === currentConversationId &&
    runningSince === null &&
    !isProcessing &&
    unanswered?.role === "user" &&
    !unanswered.runFailed
      ? unanswered.content
      : null;
  // A turn this tab lost sight of: its connection dropped, or the chat was left
  // while it was written. It comes back by itself, so nobody is asked to press.
  const missing = interrupted || leftTurnPending || answeringElsewhere;
  useTurnRecovery(
    currentConversationId !== null &&
      !isProcessing &&
      lostQuestion === null &&
      (missing || detachedTurnPending),
    async () => {
      if (currentConversationId === null) return;
      recheckTurn();
      void refreshConversations();
      const read = await rereadConversation(currentConversationId);
      // Nothing runs there any more: what the transcript holds is all there is.
      if (read && runningSince === null) acknowledgeDetachedTurn();
    },
  );
  const drawn = useMemo(
    () =>
      missing && lostQuestion === null && !isProcessing && !inRoom
        ? withMissingTurn(messages)
        : messages,
    [missing, lostQuestion, isProcessing, inRoom, messages],
  );
  const askAgain = useCallback(
    (question: string) => {
      setLostIn(null);
      sendMessage(question);
    },
    [sendMessage],
  );

  // What the file panel watches, rather than a timer. Counted from the transcript
  // rather than kept as state: a finished assistant message *is* a finished turn,
  // and a second counter would be a second answer to the same question.
  const turns = messages.filter(
    (message) => message.role === "assistant" && !message.isStreaming,
  ).length;

  // Everything attached to this conversation, deduplicated by id and in the order it
  // arrived. Derived from the messages rather than fetched: they carry their
  // attachments both live and after a reload, so the file panel can list what
  // somebody dragged in without a request for what is already on screen.
  const attachments = useMemo(() => {
    const seen = new Map<string, ChatMessageFile>();
    for (const message of messages)
      for (const file of message.files ?? [])
        seen.set(file.id, {
          ...file,
          sent: { by: message.sender?.name ?? message.account?.name, at: message.timestamp },
        });
    return [...seen.values()];
  }, [messages]);

  // Handed to the store as well as to the panel, so the file dialog's carousel
  // pages through the conversation wherever a file was clicked. In an effect
  // rather than during render: writing to a store while rendering is a side
  // effect, and React is entitled to render this twice.
  const setAvailableFiles = useFilePreviewStore((state) => state.setAvailable);
  useEffect(() => {
    setAvailableFiles(attachments);
  }, [attachments, setAvailableFiles]);

  const transcriptRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const sentTurnSpacerRef = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  const { bindScroller, behind, jumpToLatest, readFrom } = useChatViewport({
    conversationId: currentConversationId,
    messages,
    sentTurnId,
    anchorSent: !inRoom,
    mainChat,
    empty: messages.length === 0 && callPhase === "idle",
    scroller: scrollContainerRef,
    content: transcriptRef,
    spacer: sentTurnSpacerRef,
    dock: dockRef,
  });

  // Clear messages when conversation changes, but NOT when going from null to a new ID
  // (that happens when a new chat is saved - we want to keep the messages)
  useEffect(() => {
    const prevId = prevConversationIdRef.current;
    const currId = currentConversationId;

    // Skip initial mount
    if (prevId === undefined) {
      prevConversationIdRef.current = currId;
      return;
    }

    // Clear messages when:
    // 1. Going from a conversation to null (new chat)
    // 2. Switching between two different conversations
    // Do NOT clear when going from null to a conversation (new chat being saved)
    const shouldClear =
      currId === null || // Going to new chat
      (prevId !== null && prevId !== currId); // Switching between conversations

    // useChat clears the previous queue before restoring this room's
    // unconfirmed messages. Clearing it here would discard those too.
    if (shouldClear) clearMessages();

    prevConversationIdRef.current = currId;
  }, [currentConversationId, clearMessages]);

  useEffect(() => {
    if (
      currentMessages.length > 0 &&
      currentMessages[0]?.conversation_id === currentConversationId
    ) {
      // Not `clearMessages`: a re-read of this same conversation - a followed
      // turn ending, a teammate's answer landing - must not drop the reply
      // somebody is in the middle of writing. A switch has already cleared it.
      rereadMessages(
        currentMessages.map((msg) => {
          const message = conversationMessageToChatMessage(msg);
          return {
            ...message,
            // The row is what says which agent produced a turn. When it says nothing -
            // every message written before the API recorded it - and the conversation
            // had exactly *one* agent, that agent answered every turn in it, and the
            // transcript can show its face instead of a generic robot. With two the
            // guess would relabel half the thread, so it is not made.
            agentId: message.agentId ?? soleAgentId,
          };
        }),
      );
    }
  }, [currentMessages, currentConversationId, rereadMessages, soleAgentId]);

  // A turn starting here is a thread at work in the list beside it; asked once as
  // it starts, the row shows it at once, and the listing then polls until it ends.
  useEffect(() => {
    if (isProcessing) void refreshConversations();
  }, [isProcessing, refreshConversations]);

  // The sidebar's Agents says the agent is working the moment a turn starts and
  // free the moment it ends, rather than at the next poll.
  const turnAtWork = useRef(isProcessing);
  useEffect(() => {
    if (turnAtWork.current === isProcessing) return;
    turnAtWork.current = isProcessing;
    void queryClient.invalidateQueries({ queryKey: ["agents", "presence"] });
  }, [isProcessing, queryClient]);

  const { commands: slashCommands } = useSlashCommands();

  // A message sent while the draft is still saving goes out once it has landed,
  // and one that names another agent once that agent is picked.
  // A ref, not state: releasing it is a send, not something to render.
  const held = useRef<Parameters<typeof sendMessage> | null>(null);
  const send = useCallback(
    (
      content: string,
      fileIds?: string[],
      files?: ChatMessageFile[],
      mentions?: Mentionable[],
      thread?: RoomThread,
    ) => {
      // Typing on after a call: its summary has said its piece, and would otherwise
      // sit under the new turn.
      dismissCall();
      if (inRoom) {
        const post = askedAgent(mentions, thread) === undefined ? sendChatMessage : askInRoom;
        post(content, fileIds, files, mentions, undefined, thread);
        return;
      }
      // An agent brought in with `@` answers this message and the ones after it,
      // as if picked: the frame is built from the picker when it goes out.
      const named = mentions?.find((mention) => mention.kind === "participant");
      if (named && named.id !== selectedAgentId) {
        selectAgent(named.id);
        // `sendMessage` checks this computer's access for the agent picked
        // until now; the named one's check takes the message once it is picked.
        held.current = [content, fileIds, files, mentions];
        return;
      }
      if (selectedWorkflow && !named) void workflowChat.send(selectedWorkflow, content);
      else if (holdSending) held.current = [content, fileIds, files, mentions];
      else sendMessage(content, fileIds, files, mentions);
    },
    [
      inRoom,
      sendChatMessage,
      askInRoom,
      sendMessage,
      holdSending,
      dismissCall,
      selectedWorkflow,
      workflowChat,
      selectAgent,
      selectedAgentId,
    ],
  );
  useEffect(() => {
    if (held.current === null || holdSending) return;
    const waiting = held.current;
    held.current = null;
    sendMessage(...waiting);
  }, [holdSending, sendMessage]);

  // Sends again the question an answer replied to - or, given the question
  // itself (its run failed before answering), that question.
  const handleRegenerate = useCallback(
    (messageId: string) => {
      const idx = messages.findIndex((m) => m.id === messageId);
      if (idx < 0) return;
      for (let i = idx; i >= 0; i--) {
        const m = messages[i];
        if (m?.role === "user") {
          // The server retries only what was typed here, so a channel's message is asked anew.
          const ownPrompt = !m.account && (!m.sender || m.sender.user_id === meId);
          if (!ownPrompt && m.fileIds?.length) return;
          const answer = messages[idx];
          const target = answer?.runFailed ? answer.agentId : undefined;
          const retryOf =
            ownPrompt && !m.isTemporaryId && (answer?.runFailed || m.fileIds?.length)
              ? m.id
              : undefined;
          // Participant mentions take priority over the picker on the server.
          // Replaying them would start the chain again at its first agent.
          const mentions = target
            ? m.mentions?.filter((item) => item.kind !== "participant")
            : m.mentions;
          const args: Parameters<typeof sendMessage> = [
            m.content,
            m.fileIds,
            m.files,
            mentions,
            retryOf,
            undefined,
            m.replyTo ?? null,
          ];
          if (target && target !== selectedAgentId) {
            selectAgent(target);
            held.current = args;
          } else sendMessage(...args);
          return;
        }
      }
    },
    [messages, sendMessage, selectedAgentId, selectAgent, meId],
  );

  const waitingCommand = useWaitingCommandState(messages, meId, sendMessage);

  // Only the original sender may reuse a saved attachment in a shared chat.
  const lastPrompt = messages.findLast((message) => message.role === "user");
  const otherMembersFile =
    lastPrompt?.fileIds?.length &&
    (lastPrompt.account || (lastPrompt.sender && lastPrompt.sender.user_id !== meId));

  const canForkOpenConversation =
    ownsOpenConversation || openConversation?.can_fork_routine_log === true;
  const openId = openConversation?.id;
  const forking = useRef(false);
  const [forkingMessageId, setForkingMessageId] = useState<string | null>(null);
  const handleFork = useCallback(
    async (messageId: string) => {
      if (openId === undefined || forking.current) return;
      forking.current = true;
      setForkingMessageId(messageId);
      try {
        await forkConversation(openId, messageId);
      } finally {
        forking.current = false;
        setForkingMessageId(null);
      }
    },
    [forkConversation, openId],
  );

  // A prompt handed in from outside - a bubble the reader clicked in the
  // widget - goes out once the socket can carry it, and only once.
  const sentPromptRef = useRef<number | null>(null);
  useEffect(() => {
    if (prompt === null || !isConnected || holdSending || sentPromptRef.current === prompt.id) {
      return;
    }
    sentPromptRef.current = prompt.id;
    sendMessage(
      prompt.text,
      prompt.files?.map((file) => file.id),
      prompt.files,
    );
  }, [prompt, isConnected, holdSending, sendMessage]);

  // Slash command handlers - passed down to ChatInput so the / palette can
  // run them locally without going through the agent.
  const slashContext = {
    clearChat: clearMessages,
    regenerateLast: inRoom
      ? undefined
      : () => {
          const last = messages.findLast((message) => message.role === "assistant");
          if (last) handleRegenerate(last.id);
        },
    openSettings: () => {
      [...document.querySelectorAll<HTMLButtonElement>("[data-chat-settings-trigger]")]
        .find((trigger) => trigger.getClientRects().length > 0)
        ?.click();
    },
  };

  if (roomDisabled) return <RoomsDisabled />;
  return (
    <>
      <LocalAccessDialog />
      <WaitingCommandContext value={waitingCommand}>
        <ChatUI
          askAllLocked={askAllLocked}
          composerDraft={composerDraft}
          hasEarlierMessages={hasEarlierMessages}
          isLoadingEarlier={isLoadingEarlier}
          loadEarlierMessages={loadEarlierMessages}
          messages={drawn}
          present={present}
          typing={typing}
          absent={absent}
          onAbsentDone={() => setAbsent(null)}
          typingInThread={typingInThread}
          onTyping={notifyTyping}
          isConnected={isConnected}
          isProcessing={isProcessing}
          compacting={compacting}
          compactionImpossible={compactionImpossible}
          sandboxPreparing={sandboxPreparing}
          answerLost={lostQuestion !== null}
          onAskAgain={lostQuestion === null ? undefined : () => askAgain(lostQuestion)}
          personalGaps={personalGaps}
          // The live turn's cost while there is one, and the newest measured answer in
          // the transcript otherwise - which is what makes the strip appear on a
          // conversation somebody has just reopened instead of after their next message.
          lastUsage={lastUsage ?? latestUsage(currentMessages, currentConversationId)}
          contextWindow={contextWindow}
          agentCapabilities={agentCapabilities}
          environmentControls={
            mainChat &&
            !testing &&
            !readOnly &&
            selectedAgent?.can_run &&
            environmentPanels.length > 0 &&
            (currentConversationId === null || newlyCreated || listed?.user_id === meId)
              ? {
                  agentId: selectedAgent.id,
                  panels: environmentPanels,
                  target: executionTarget,
                  localDesktop,
                }
              : undefined
          }
          agentModel={agentModel}
          // Only for the thread that is actually open. The store keeps the transcript
          // it last loaded, so between clicking another conversation and its messages
          // arriving this figure belongs to the one just left - the same reason
          // `latestUsage` is given the id rather than trusting the list.
          conversationCost={currentConversationId === null ? null : currentCost}
          delegations={delegations}
          browses={browses}
          workspaceActivity={workspaceActivity}
          conversationId={currentConversationId}
          turns={turns}
          attachments={attachments}
          openingConversationId={
            requestedConversationId !== currentConversationId ? requestedConversationId : null
          }
          loadingMessages={
            currentConversationId !== null && isConversationLoading && messages.length === 0
          }
          isArchived={isArchived}
          ownConversation={ownsOpenConversation ? openConversation : null}
          roomParticipants={openConversation?.agents}
          readOnly={readOnly}
          viewOnly={viewOnly}
          accessState={
            access.failed && !newlyCreated
              ? "error"
              : !accessKnown
                ? "checking"
                : (listed?.origin ?? access.conversation?.origin) === "routine"
                  ? "routine"
                  : undefined
          }
          inRoom={inRoom}
          linkedMessageId={linkedMessageId}
          onRetryAccess={access.retry}
          sendMessage={send}
          // A room's message needs no agent: one sent without one is for its people.
          missingRecipient={
            !inRoom &&
            !selectedWorkflow &&
            (!selectedAgentId || (!agentFixed && (!selectedAgent || !isRunnable(selectedAgent))))
          }
          steers={steers}
          // Kept here as well as pushed into the hook, because the context gauge is a
          // share of *this* model's window: a switch has to move the figure at once,
          // and one carried over from a 1M-context model reads "50%" for a history
          // that is really at 390% of a 128K one.
          onModelProfileChange={(profileId) => {
            setModelProfile(profileId);
          }}
          // Only into the hook: nothing on screen is a share of it, unlike the
          // context gauge the model switch has to move.
          onApprovalModeChange={setApprovalMode}
          onRegenerate={readOnly || inRoom || otherMembersFile ? undefined : handleRegenerate}
          onFork={canForkOpenConversation && accessKnown ? handleFork : undefined}
          forkingMessageId={forkingMessageId}
          forkedFrom={openConversation?.forked_from ?? null}
          onOpenForkSource={(id) => void turnChat(() => selectConversation(id))}
          pins={pins}
          slashContext={slashContext}
          slashCommands={slashCommands}
          queuedMessages={queuedMessages}
          onCancelQueued={cancelQueued}
          onRetryQueued={retryQueued}
          onResumeQueued={resumeQueued}
          onSendQueuedNow={canSteer ? sendQueuedNow : undefined}
          askedId={inRoom ? sentTurnId : null}
          onMoveQueued={moveQueued}
          transcriptRef={transcriptRef}
          bindScroller={bindScroller}
          dockRef={dockRef}
          behindLatest={behind}
          onJumpToLatest={jumpToLatest}
          readFrom={readFrom}
          sentTurnSpacerRef={sentTurnSpacerRef}
          pendingApproval={pendingApproval}
          roomDecisions={roomDecisions}
          roomWaiting={roomWaiting}
          onResumeDecisions={sendResumeDecisions}
          mayRememberApproval={mayRememberApproval}
          pendingQuestions={pendingQuestions}
          submittingQuestions={submittingQuestions}
          questionTarget={questionTarget}
          onAnswerQuestions={sendAskUserResponses}
          pendingConnection={pendingConnection}
          onConnectionResponse={sendConnectionResponse}
          onStop={stopGeneration}
          isStopping={isStopping}
          isFollowingOtherTurn={isFollowingOtherTurn}
          canStopParked={canStopParked}
          voice={voice}
          onStartCall={startCall}
          emptyState={emptyState}
          aboveComposer={aboveComposer}
          agentFixed={agentFixed}
          testingDraft={testing?.draft ?? false}
          incomingFiles={incomingFiles ?? sharedHere}
          onVisualReport={reportVisual}
        />
      </WaitingCommandContext>
    </>
  );
}

interface EnvironmentControls {
  agentId: string;
  panels: readonly WorkspaceEnvironment[];
  target: EnvironmentExecutionTarget;
  localDesktop: boolean;
}

interface ChatUIProps {
  /** The selected agent hides calls this person may not see; see `locksAskAll`. */
  askAllLocked: boolean;
  environmentControls?: EnvironmentControls;
  composerDraft?: ComposerDraft;
  hasEarlierMessages: boolean;
  isLoadingEarlier: boolean;
  loadEarlierMessages: () => Promise<void>;
  /** Tell the running turn how one of its drawings rendered. */
  onVisualReport?: (toolCallId: string, errors: string[]) => void;
  /** Replaces the generic empty-conversation suggestions. */
  emptyState?: (onPick: (prompt: string) => void) => React.ReactNode;
  aboveComposer?: React.ReactNode;
  agentFixed: boolean;
  /** The Builder's test panel running the draft, which is what `@` then offers from. */
  testingDraft: boolean;
  incomingFiles: IncomingFiles | null;
  messages: import("@/types").ChatMessage[];
  isConnected: boolean;
  isProcessing: boolean;
  /** The summary in flight, drawn above the composer. Null when none is. */
  compacting: Compaction | null;
  /** A window with no room for a summary, drawn in its place. Null when there is. */
  compactionImpossible: Compaction | null;
  /** True while the run's sandbox is still being opened. See `SandboxPreparingNotice`. */
  sandboxPreparing?: boolean;
  /** True when the turn ended without an answer - its process died under it. */
  answerLost?: boolean;
  /** Ask the unanswered question again. */
  onAskAgain?: () => void;
  /** The agent's personal MCP services this person cannot reach, drawn as a card with the button that connects one. */
  personalGaps: PersonalServiceGap[];
  /** What the last turn cost, drawn under the input. Null until one has run. */
  lastUsage: TurnUsage | null;
  /** What the whole thread has cost, from the server. Null until a transcript loads. */
  conversationCost: ConversationCost | null;
  /** The window the context gauge is a share of, or null when nobody knows it. */
  contextWindow: number | null;
  /** The selected agent's published model, shown as current in the model picker. */
  agentModel: PublishedModel | null;
  agentCapabilities: string[] | null;
  /**
   * The turn's delegations, drawn under the transcript.
   *
   * Under it rather than inside the assistant message, and they outlive the turn's
   * `complete` - a background delegation reports after the parent has answered.
   */
  delegations: Delegation[];
  /** The turn's browses, for the live preview panel. See `BrowserPanel`. */
  browses: Browse[];
  workspaceActivity?: WorkspaceActivity | null;
  /** The conversation the file panel reads, or null before one exists. */
  conversationId: string | null;
  /** Who has the conversation open, the reader included. */
  present: ChatPerson[];
  /** Who else is writing a message in it right now. */
  typing: ChatPerson[];
  /** Who the reader's last message named that is not in the room they own. */
  absent: { roomId: string; people: UnreachedPerson[] } | null;
  onAbsentDone: () => void;
  typingInThread?: (root: string) => ChatPerson[];
  /** The reader typed - for the room to hear. */
  onTyping: (threadId?: string) => void;
  /**
   * How many turns have finished. Bumped so the file panel re-reads when the
   * files could have changed, rather than polling for a change it can be told
   * about.
   */
  turns: number;
  /** What people attached, for the file panel to list beside the agent's own. */
  attachments: ChatMessageFile[];
  /** A link can name the target before its transcript has selected it in the store. */
  openingConversationId: string | null;
  loadingMessages: boolean;
  /** True for an archived conversation - the composer is closed with a notice. */
  isArchived?: boolean;
  /** The open conversation when it is the reader's own: its actions are offered beside the chat. */
  ownConversation?: Conversation | null;
  roomParticipants?: Conversation["agents"];
  viewOnly?: boolean;
  readOnly: boolean;
  accessState?: "checking" | "error" | "routine";
  /** A room: people write to each other, so nothing about an agent is offered (#3902). */
  inRoom?: boolean;
  /** The message a link names (`?message=`); in a room, a reply opens its thread. */
  linkedMessageId?: string | null;
  onRetryAccess: () => void;
  missingRecipient: boolean;
  sendMessage: (
    content: string,
    fileIds?: string[],
    files?: import("@/types").ChatMessageFile[],
    mentions?: Mentionable[],
    /** The room's thread it is written in, from the thread's own composer. */
    thread?: RoomThread,
  ) => void;
  onModelProfileChange?: (profileId: string | null) => void;
  onApprovalModeChange?: (mode: import("./chat-controls").ApprovalMode) => void;
  onRegenerate?: (messageId: string) => void;
  onFork?: (messageId: string) => void;
  forkingMessageId?: string | null;
  forkedFrom?: ConversationForkOrigin | null;
  onOpenForkSource?: (conversationId: string) => void;
  pins?: PinnedPrompts;
  slashContext?: import("./slash-commands").SlashCommandContext;
  slashCommands?: import("./slash-commands").SlashCommand[];
  queuedMessages?: import("@/hooks/use-chat").QueuedMessage[];
  onCancelQueued?: (id: string) => void;
  /** Sends a message the server refused again, in its place in the queue. */
  onRetryQueued?: (id: string) => void;
  onResumeQueued?: () => void;
  /** Sends one queued message into the running task instead of after it. */
  onSendQueuedNow?: (id: string) => void;
  /** Moves one queued message to another place in the order they are sent. */
  onMoveQueued?: (id: string, to: number) => void;
  /** What a message typed while the agent works does (#2087). */
  steers?: SteerDraft[];
  /** The transcript's content, whose growth the scroller follows. */
  transcriptRef: React.RefObject<HTMLDivElement | null>;
  bindScroller: (element: HTMLDivElement | null) => void;
  dockRef: React.RefObject<HTMLDivElement | null>;
  /** Whether the newest message is well below what is in view. */
  behindLatest?: boolean;
  onJumpToLatest?: () => void;
  /** Start the reader at a line above what they see. */
  readFrom: (element: HTMLElement) => void;
  sentTurnSpacerRef: React.RefObject<HTMLDivElement | null>;
  pendingApproval?: PendingApproval | null;
  /** A room's answered calls by run, and who answered them. */
  roomDecisions?: Record<string, Record<string, RoomDecision>>;
  /** A room's calls waiting on somebody else, by run, shown with no answer in them. */
  roomWaiting?: Record<string, PendingApproval>;
  onResumeDecisions?: (
    decisions: Decision[],
    requests?: ActionRequest[],
    roomRunId?: string,
  ) => void;
  mayRememberApproval?: boolean;
  pendingQuestions?: AskUserQuestion[] | null;
  submittingQuestions?: boolean;
  questionTarget?: { id: string; messageId: string | null; toolCallIds: string[] } | null;
  onAnswerQuestions?: (answers: AskUserAnswer[]) => void;
  /** The service a paused run waits for the person to connect. */
  pendingConnection?: ConnectionRequest | null;
  onConnectionResponse?: (connected: boolean) => void;
  onStop?: () => void;
  /** Tell the agent at work in this room something, whoever asked it. */
  /** The message this tab last sent to the room's main line, by the id it was drawn with. */
  askedId: string | null;
  isStopping?: boolean;
  isFollowingOtherTurn?: boolean;
  canStopParked?: boolean;
  /** The voice call this page holds (#54): its bar stands in for the composer while it is on. */
  voice: VoiceSession;
  /** Start a call to the selected agent, in this conversation. */
  onStartCall: (transport: VoiceTransport) => void;
}

function ChatUI(props: ChatUIProps) {
  // Cards, workspace selection and the rail must agree on which segments form a turn.
  const { inRoom, messages } = props;
  const threads = useMemo(() => (inRoom ? threadsOf(messages) : null), [inRoom, messages]);
  const threadRoots = useMemo(() => (threads ? new Set(threads.keys()) : undefined), [threads]);
  const line = useMemo(() => (inRoom ? roomLine(messages) : messages), [inRoom, messages]);
  const transcript = useChatTurns(line, threadRoots);
  const apps = useMemo(
    () => conversationApps(threads?.size ? roomTurns(messages, transcript) : transcript),
    [messages, threads, transcript],
  );
  const sources = useConversationSources(messages);
  // Only what this column draws: a drawing opens where its answer stands.
  const visuals = useMemo(() => conversationVisuals(line), [line]);
  return (
    <ChatWorkspaceProvider
      apps={apps}
      sources={sources}
      visuals={visuals}
      shared
      room={inRoom}
      conversationId={props.conversationId}
      environmentPanels={props.environmentControls?.panels}
    >
      <CurrentBrowserAdmissionProvider
        conversationId={props.conversationId}
        agentId={props.environmentControls?.agentId ?? null}
        target={props.environmentControls?.target}
      >
        <ChatUIContent {...props} transcript={transcript} threads={threads} />
      </CurrentBrowserAdmissionProvider>
    </ChatWorkspaceProvider>
  );
}

function ChatUIContent({
  threads,
  transcript,
  askAllLocked,
  environmentControls,
  hasEarlierMessages,
  isLoadingEarlier,
  loadEarlierMessages,
  messages,
  present,
  typing,
  absent,
  onAbsentDone,
  onTyping,
  typingInThread,
  isConnected,
  isProcessing,
  compacting,
  compactionImpossible,
  sandboxPreparing = false,
  answerLost = false,
  onAskAgain,
  personalGaps,
  lastUsage,
  conversationCost,
  contextWindow,
  agentModel,
  agentCapabilities,
  delegations,
  browses,
  workspaceActivity,
  conversationId,
  turns,
  attachments,
  openingConversationId,
  loadingMessages,
  isArchived,
  ownConversation = null,
  roomParticipants,
  viewOnly = false,
  readOnly,
  accessState,
  inRoom = false,
  linkedMessageId = null,
  onRetryAccess,
  missingRecipient,
  sendMessage,
  onModelProfileChange,
  onApprovalModeChange,
  onRegenerate,
  onFork,
  forkingMessageId,
  forkedFrom,
  onOpenForkSource,
  pins,
  slashContext,
  slashCommands,
  queuedMessages,
  onCancelQueued,
  onRetryQueued,
  onResumeQueued,
  onSendQueuedNow,
  onMoveQueued,
  steers = [],
  transcriptRef,
  bindScroller,
  dockRef,
  behindLatest = false,
  onJumpToLatest,
  readFrom,
  sentTurnSpacerRef,
  pendingApproval,
  roomDecisions,
  roomWaiting,
  onResumeDecisions,
  mayRememberApproval,
  pendingQuestions,
  submittingQuestions = false,
  questionTarget,
  onAnswerQuestions,
  pendingConnection,
  onConnectionResponse,
  onStop,
  askedId,
  isStopping = false,
  isFollowingOtherTurn = false,
  canStopParked = false,
  voice,
  onStartCall,
  emptyState,
  aboveComposer,
  agentFixed,
  testingDraft,
  incomingFiles,
  composerDraft,
  onVisualReport,
}: ChatUIProps & {
  transcript: ChatUIProps["messages"];
  threads: ReturnType<typeof threadsOf> | null;
}) {
  const composerFocusRequest = useConversationStore((state) => state.composerFocusRequest);
  // A new chat receiving its first server ID is still the same draft scope.
  const createdId = useConversationStore((state) => state.createdConversationId);
  const t = useTranslations("chat");
  const latestRoutineAnswer = messages.findLast(
    (message) =>
      message.role === "assistant" &&
      !message.isTemporaryId &&
      !message.isStreaming &&
      !message.runWaitingFor &&
      !message.runFailed &&
      !message.wasStopped &&
      message.content.trim().length > 0,
  );
  const mainChat = useMainChat();
  const minimalComposer = useMinimalComposer();
  // The AI Architect's window: its composer carries the chat's shield and ⋯.
  const architect = minimalComposer && !mainChat;
  const tDictation = useTranslations("chat.dictation");
  const tActivity = useTranslations("pages.runs");
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const {
    status,
    failed: dictationStatusFailed,
    engine,
    mic,
    maxSeconds,
    state: dictationState,
    actions: dictationActions,
  } = useAgentDictation(selectedAgentId);
  const cancelDictation = dictationActions.cancel;
  const { can } = usePermissions();
  const voiceSettingsHref =
    activeOrgId !== null && can(Perm.orgSettings)
      ? `${ROUTES.ORG_MEMBERS(activeOrgId)}?tab=voice`
      : null;
  // The agent's own override is the other way to set it up, for whoever may
  // edit agents - the Voice card sits on the agent's Build tab.
  const agentVoiceHref =
    selectedAgentId !== null && can(Perm.agentsEdit)
      ? `${ROUTES.AGENT_DETAIL(selectedAgentId)}#${AGENT_DICTATION_ANCHOR}`
      : null;
  const agentCallsHref =
    selectedAgentId !== null && can(Perm.agentsEdit)
      ? `${ROUTES.AGENT_DETAIL(selectedAgentId)}#${AGENT_CALLS_ANCHOR}`
      : null;
  const hasAgent = selectedAgentId !== null;
  // The apps keep what is written without a connection in the outbox and send
  // it when one comes back (#2097), so their composer stays open; a browser
  // tab keeps nothing, and waits for the socket.
  const keepsOutbox = useMounted() && offlineAvailable();
  const dictationStrip =
    engine !== "browser"
      ? dictationHint(
          {
            state: dictationState,
            actions: dictationActions,
            maxSeconds,
            voiceSettingsHref,
            agentVoiceHref,
            canManageConnections: can(Perm.connectionsManage),
            // `ChatInput` says "Inserted N words" in its status region.
            insertAnnounced: true,
          },
          tDictation,
        )
      : null;
  const recordingPhase =
    dictationState.phase === "recording" || dictationState.phase === "transcribing";
  // The pill above the composer while a recording is made and transcribed.
  const serverDictating =
    engine !== "browser" && (dictationState.phase === "requesting" || recordingPhase);
  // The browser's recognition, while it listens: how to stop it, from the composer.
  const [stopBrowserDictation, setStopBrowserDictation] = useState<StopBrowserDictation | null>(
    null,
  );
  const onListeningChange = useCallback(
    (stop: StopBrowserDictation | null) => setStopBrowserDictation(() => stop),
    [],
  );
  const browserLevel = useAudioLevel(stopBrowserDictation ? mic.stream : null);
  // The latest answer's next steps sit on the composer until somebody types
  // their own (#2301).
  const [drafting, setDrafting] = useState(false);
  const nextSteps = drafting ? [] : nextStepsOf(messages, isProcessing);
  const [projectDialog, setProjectDialog] = useState<ProjectDialog | null>(null);
  const chatProject = useChatProject(conversationId, !agentFixed);
  // Offered by `@` only while the chat can still choose its project, as the `+` is.
  const projectMentions = useProjectMentions(!agentFixed && conversationId === null);
  // Teammates, whom a message can be for (#3746); a Builder test is nobody's to read.
  const [mainPalette, setMainPalette] = useState(false);
  const [threadPalette, setThreadPalette] = useState(false);
  const peopleMentions = usePeopleMentions(
    conversationId,
    !testingDraft && can(Perm.membersView) && (mainPalette || threadPalette),
  );
  // Other agents `@` can bring into the chat: each answers as itself when named.
  const participants = useChatParticipants(!agentFixed && !testingDraft, inRoom);
  // A room's replies are read in their thread, opened beside the room (#3902).
  const { user: authUser } = useAuthStore();
  const draftScope = [authUser?.id, activeOrgId, conversationId].join(":");
  const [threadDrafts, setThreadDrafts] = useState<{
    scope: string;
    byRoot: Record<string, ThreadDraft>;
  }>({ scope: draftScope, byRoot: {} });
  const [openThread, setOpenThread] = useState<{
    conversationId: string | null;
    rootId: string;
    /** The reply in it the next message answers. */
    quoted?: MessageReply;
  } | null>(null);
  if (threadDrafts.scope !== draftScope) {
    setThreadDrafts({ scope: draftScope, byRoot: {} });
    setOpenThread(null);
  }
  const presentIds = useMemo(() => new Set(present.map((person) => person.user_id)), [present]);
  // In a room a decision is read under the agent's message that asked for it, by
  // everybody there, rather than over the composer of whoever happens to look.
  const roomApproval = useCallback(
    (runId: string) =>
      onResumeDecisions ? (
        <RoomApproval
          approval={
            pendingApproval?.runId === runId ? pendingApproval : (roomWaiting?.[runId] ?? null)
          }
          decisions={roomDecisions?.[runId]}
          onDecisions={(decisions, requests) => onResumeDecisions(decisions, requests, runId)}
          mayRemember={mayRememberApproval}
          disabled={readOnly || !isConnected || isStopping}
        />
      ) : null,
    [
      pendingApproval,
      roomDecisions,
      roomWaiting,
      onResumeDecisions,
      mayRememberApproval,
      readOnly,
      isConnected,
      isStopping,
    ],
  );
  const closeThread = useCallback(() => setOpenThread(null), []);
  const { showThread } = useRequiredChatWorkspace();
  const questionInteraction: QuestionInteraction | null =
    pendingQuestions?.length && onAnswerQuestions
      ? {
          id: questionTarget?.id ?? "question",
          messageId:
            questionTarget?.messageId ??
            messages.findLast((message) => message.role === "assistant")?.id ??
            null,
          toolCallIds: questionTarget?.toolCallIds ?? [],
          questions: pendingQuestions,
          submitting: submittingQuestions,
          disabled: readOnly || !isConnected || isStopping,
          onAnswer: onAnswerQuestions,
        }
      : null;
  // The sidebar can identify a room before its metadata arrives. Reserve its
  // layout without letting a cached list decide access, moderation or routing.
  const checkingLayout = mainChat && (openingConversationId !== null || accessState === "checking");
  const { rooms, isLoading: loadingRooms } = useRooms({ enabled: inRoom || checkingLayout });
  const targetRoom = rooms.find(
    (candidate) => candidate.id === (openingConversationId ?? conversationId),
  );
  const room = inRoom && openingConversationId === null ? targetRoom : undefined;
  const roomPage = useRoomPage();
  // A chat's address opens as a chat until the rooms say otherwise: guessing a
  // room while they load drew every chat in a room's width first.
  const openingRoom = checkingLayout && (roomPage || !!targetRoom);
  const isLoadingConversation =
    openingConversationId !== null ||
    loadingMessages ||
    openingRoom ||
    (checkingLayout && loadingRooms);
  // A room the person is in is known by name before its messages are read.
  const headerRoom = room ?? (openingRoom ? targetRoom : undefined);
  const wasLoading = useRef(isLoadingConversation);
  useLayoutEffect(() => {
    if (wasLoading.current && !isLoadingConversation) fadeIn(transcriptRef.current);
    wasLoading.current = isLoadingConversation;
  }, [isLoadingConversation, transcriptRef]);
  const keeps = useRoomMessageActions(room && !room.is_archived && !readOnly ? room.id : undefined);
  const { people, readers } = useRoomPeople(room?.id);
  const firstUnread = useFirstUnread(room, transcript, {
    ready: !isLoadingConversation,
    myId: authUser?.id,
  });
  useEffect(() => {
    if (firstUnread === null || linkedMessageId != null) return;
    const line = transcriptRef.current?.querySelector<HTMLElement>("[data-first-unread]");
    if (line) readFrom(line);
    // A link names where to read from, and its own scroll wins.
  }, [firstUnread, linkedMessageId, readFrom]);
  const [askedReaders, setAskedReaders] = useState<ChatMessage | null>(null);
  const quotes = useQueryClient();
  const roomThreads = useMemo<RoomThreads | null>(() => {
    if (!threads) return null;
    return {
      people,
      firstUnread,
      readers,
      onReaders: setAskedReaders,
      roomId: conversationId ?? undefined,
      myId: authUser?.id,
      canModerate: room?.my_role === "owner",
      forgetQuotes: () => conversationId && forgetRoomQuotes(quotes, conversationId),
      keep: keeps.forMessage,
      open: (rootId) => {
        setOpenThread({ conversationId, rootId });
        showThread();
      },
      replies: (messageId) => threads.get(messageId) ?? [],
      present: presentIds,
      approval: roomApproval,
      waiting: (runId) => pendingApproval?.runId === runId || roomWaiting?.[runId] !== undefined,
    };
  }, [
    pendingApproval,
    roomWaiting,
    threads,
    conversationId,
    presentIds,
    roomApproval,
    authUser?.id,
    room?.my_role,
    keeps.forMessage,
    people,
    firstUnread,
    readers,
    quotes,
    showThread,
  ]);
  // A link to a reply - a mention's notice - names a message read in its
  // thread, which has to be open before the link can go to it.
  const linkedRoot = inRoom
    ? messages.find((message) => message.id === linkedMessageId)?.replyTo?.messageId
    : undefined;
  const [linkedOpened, setLinkedOpened] = useState<string | undefined>(undefined);
  if (linkedMessageId == null && linkedOpened !== undefined) setLinkedOpened(undefined);
  if (linkedRoot !== undefined && linkedMessageId && linkedMessageId !== linkedOpened) {
    // Once per link, during render as React adjusts state to a new prop:
    // closing the thread afterwards keeps it closed.
    setLinkedOpened(linkedMessageId);
    setOpenThread({ conversationId, rootId: linkedRoot });
  }
  useEffect(() => {
    if (linkedOpened !== undefined) showThread();
  }, [linkedOpened, showThread]);
  // Whoever asked an agent reads its answer as it is written, which is under their
  // question. Once per question, so a thread they closed stays closed.
  const [answerOpened, setAnswerOpened] = useState<string | null>(null);
  const answeredRoot =
    askedId !== null && askedId !== answerOpened
      ? transcript.find((message) => (message.renderKey ?? message.id) === askedId)?.id
      : undefined;
  if (answeredRoot && threads?.get(answeredRoot)?.some((reply) => reply.role === "assistant")) {
    setAnswerOpened(askedId);
    if (openThread === null) setOpenThread({ conversationId, rootId: answeredRoot });
  }
  const threadRoot =
    inRoom && openThread?.conversationId === conversationId
      ? transcript.find((message) => message.id === openThread.rootId)
      : undefined;
  // The reply being answered may be withdrawn while its answer is written.
  const quoted = messages.some(
    (message) => message.id === openThread?.quoted?.messageId && message.roomRemoved,
  )
    ? undefined
    : openThread?.quoted;
  const thread = threadRoot && roomThread(threadRoot, quoted);
  // Whoever answered here last is the likeliest to be asked next.
  const lastAgentId = inRoom ? messages.findLast((message) => message.agentId)?.agentId : undefined;
  const roomAgentId = lastAgentId ?? (inRoom ? participants[0]?.id : undefined);
  const roomAgent = roomAgentId ? { id: roomAgentId, answers: false } : undefined;
  const quoteInThread = useCallback(
    (quoted?: MessageReply) => setOpenThread((open) => open && { ...open, quoted }),
    [],
  );
  // Keep old threads reachable without fetching a room's entire history just
  // because a recent reply points outside the current page. Linked replies are
  // already handled by useLinkedMessage. Only an explicit click pages back here.
  const earlierThreads = useMemo(() => {
    if (!threads || !hasEarlierMessages) return [];
    const loaded = new Set(transcript.map((message) => message.id));
    return [...threads].filter(([id]) => !loaded.has(id));
  }, [threads, hasEarlierMessages, transcript]);
  const lastRootPage = useRef<string | null>(null);
  useEffect(() => {
    if (
      !inRoom ||
      !openThread ||
      openThread.conversationId !== conversationId ||
      threadRoot ||
      linkedRoot === openThread.rootId ||
      isLoadingEarlier ||
      isLoadingConversation ||
      !hasEarlierMessages
    )
      return;
    const cursor = messages[0]?.id;
    if (!cursor || lastRootPage.current === cursor) return;
    lastRootPage.current = cursor;
    void loadEarlierMessages();
  }, [
    inRoom,
    openThread,
    conversationId,
    threadRoot,
    linkedRoot,
    isLoadingEarlier,
    isLoadingConversation,
    hasEarlierMessages,
    messages,
    loadEarlierMessages,
  ]);
  // What the composer is handed from outside it: the caller's files, or a
  // comment pointed at the browser's page. The newer wins, and a caller's new
  // files replace a comment the way a comment replaces them.
  const [incoming, setIncoming] = useState(incomingFiles);
  const [handedIn, setHandedIn] = useState(incomingFiles);
  if (handedIn !== incomingFiles) {
    setHandedIn(incomingFiles);
    setIncoming(incomingFiles);
  }
  const commentOnPage = useCallback(
    ({ file, text }: PageComment) => setIncoming({ id: Date.now(), files: [file], text }),
    [],
  );
  // The Architect's window and the Builder's test panel: a narrow column beside
  // a page, with no room for the rail and no use for the full chat's spacing.
  const compact = useInChatScope();

  // A voice call (#54): offered in Send's place when the selected agent can take
  // one, crossed out with the reason when it cannot - in the narrow windows too.
  // The test panel runs the draft while a call runs what is published, so there
  // the button says so.
  const tVoice = useTranslations("chat.voice");
  const offerCall = hasAgent;
  const { readiness, failed: readinessFailed } = useVoiceReadiness(
    offerCall ? selectedAgentId : null,
  );
  const onCall = callActive(voice);
  const startCall = () => {
    stopBrowserDictation?.("abort");
    if (dictationState.phase !== "idle") cancelDictation();
    onStartCall(readiness?.transport ?? voice.call.transport ?? "webrtc");
  };
  // A phone shortcut's "Voice call" or "Dictate" (#2097), acted on once this
  // agent's readiness is known: started as its button would be, or dropped
  // where the button is crossed out - which then says why.
  const intent = useComposerIntentStore((state) => state.intent);
  const clearIntent = useComposerIntentStore((state) => state.clear);
  const callRequested = intent === "call" && offerCall && (readiness !== null || readinessFailed);
  const callOnRequest = useEffectEvent(() => {
    clearIntent();
    if (readiness?.available && !onCall && !isProcessing && !readOnly) startCall();
  });
  useEffect(() => {
    if (callRequested) callOnRequest();
  }, [callRequested]);
  const dictateNow = intent === "dictate" && hasAgent && (status !== null || dictationStatusFailed);
  const voiceHint = voiceFailureHint(
    { call: voice.call, onRetry: startCall, onDismiss: voice.dismiss },
    tVoice,
  );
  const callHint = useVoiceCallHint({
    session: voice,
    canDecide: can(Perm.approvalsDecide),
    onShowApproval: showVoiceApproval,
    active: onCall,
  });
  const composerStrip = voiceHint ?? callHint ?? dictationStrip;
  const recordingPill = serverDictating
    ? {
        key: "dictation",
        node: (
          <DictationPill
            subtle={minimalComposer}
            state={dictationState}
            actions={dictationActions}
          />
        ),
      }
    : stopBrowserDictation
      ? {
          key: "browser",
          node: (
            <BrowserDictationPill
              subtle={minimalComposer}
              level={browserLevel}
              onDone={() => stopBrowserDictation()}
            />
          ),
        }
      : null;
  // Focus went into the call bar when the call started. When the call is over
  // it goes to the box after "continue in text", and otherwise back to the call
  // button - but only if it was lost with the bar, never taken from where the
  // person has since put it.
  const callButtonRef = useRef<HTMLSpanElement>(null);
  const continueInText = useRef(false);
  const phoneLayout = usePhoneLayout();
  const needsRoomConsent = useAiConsentRequired() && inRoom;
  const reader = useRef<Reader | null>(null);
  const allowReader = mainChat && phoneLayout && !onCall && !recordingPill && supportsReader();
  useFocusAfterCall(onCall, (lost) => {
    if (continueInText.current) {
      dockRef.current?.querySelector<HTMLElement>('[role="textbox"]')?.focus();
    } else if (lost) {
      const target =
        callButtonRef.current?.querySelector("button") ??
        dockRef.current?.querySelector<HTMLButtonElement>("[data-chat-attach-trigger]");
      target?.focus({ preventScroll: true });
    }
    continueInText.current = false;
  });
  const endForText = () => {
    continueInText.current = true;
    voice.end();
  };

  // The rail's ticks, built from the transcript already on screen rather than
  // from a query of its own: one list, drawn twice.
  const { agents: knownAgents } = useAgents({ includeArchived: true });
  const relay = useMemo(
    () => (inRoom && !compact ? roomRelay(messages, knownAgents) : null),
    [inRoom, compact, messages, knownAgents],
  );
  // The agent this thread is addressed to, which is the one handing work out.
  const delegatingAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const roomDropArea = useRef<HTMLDivElement>(null);
  const threadKey = draftScope + ":" + threadRoot?.id;
  const callAgent = knownAgents.find((agent) => agent.id === selectedAgentId);
  const router = useConsoleRouter();
  // A spoken turn's time until its saved message brings its own. Captions
  // arrive only once the call is live, which is when it has a start.
  const callStartedAt = useMemo(() => new Date(voice.call.startedAt ?? 0), [voice.call.startedAt]);
  // The turns the transcript already holds, so a call's live caption is not drawn beside its saved message.
  const savedTurns = useMemo(
    () => new Set(messages.flatMap((message) => (message.turnId ? [message.turnId] : []))),
    [messages],
  );
  const agentNames = useMemo(
    () =>
      new Map(
        knownAgents.map(
          (agent) =>
            [
              agent.id,
              // The slug travels with the name because the face is drawn from it.
              // Without it the rail's card fell back to an empty seed, so every
              // agent wore the same generated face there - and a different one
              // from the avatar beside its own answer in the transcript.
              {
                name: agent.name,
                slug: agent.slug,
                hasAvatar: agent.has_avatar,
                colorSlot: agent.avatar_color,
              },
            ] as const,
        ),
      ),
    [knownAgents],
  );
  const showRail = !compact && !phoneLayout;
  // A room is read as a messenger; only a chat is searched for what was asked.
  const showJumps = showRail && !inRoom && !openingRoom;
  const railEntries = useMemo(
    () =>
      showJumps
        ? transcript.flatMap((message) =>
            message.role === "user"
              ? [
                  {
                    id: message.id,
                    author:
                      message.sender && message.sender.user_id !== authUser?.id
                        ? message.sender.name
                        : message.senderGone
                          ? t("rail.formerMember")
                          : (accountName(namedAccount(message, authUser?.id), tActivity) ??
                            undefined),
                    preview: message.content ?? "",
                  },
                ]
              : [],
          )
        : [],
    [showJumps, transcript, authUser, t, tActivity],
  );
  // The usage meter and closed Files button share the default listing. Only
  // the open panel needs to resolve and read a specific file location.
  const { workspace } = useConversationWorkspace(conversationId);
  const usageReadings = useUsageReadings({
    usage: lastUsage,
    workspace,
    total: conversationCost,
    contextWindow,
  });
  const queue = onCancelQueued && (
    <PendingMessages
      messages={queuedMessages ?? []}
      steers={steers}
      onCancel={onCancelQueued}
      onRetry={onRetryQueued}
      onResume={onResumeQueued}
      waitingForNetwork={!isConnected}
      onSendNow={onSendQueuedNow}
      onMove={onMoveQueued}
      className={messages.length > 0 ? "pt-3 pb-4" : "chat-composer-width mb-2"}
    />
  );
  const answeredBy = messages.findLast((message) => message.agentId)?.agentId;
  const conversationActions = ownConversation && !viewOnly ? ownConversation : null;
  // On a phone the title opens the chat menu, and the workspace is a
  // row in it: the folder button stays mounted, hidden, as the one that opens it.
  const barSlot = usePhoneChatBarSlot();
  const menuInBar = mainChat && phoneLayout && barSlot !== null;
  const hasWorkspace = conversationId !== null && messages.length > 0;
  const openWorkspace = () =>
    filesSlot?.querySelector<HTMLButtonElement>('button[data-tour="chat-workspace-open"]')?.click();
  const conversationDialogs = useOpenConversationDialogs(conversationActions);
  // The floating controls become the phone title and answerer picker.
  const chatMenu = (floating: boolean) => (
    <ChatControls
      floating={floating}
      // Nothing has been said yet, so there is nothing about this chat to open.
      disabled={messages.length === 0 && !isLoadingConversation}
      onModelProfileChange={onModelProfileChange}
      onOpenWorkspace={(menuInBar || architect) && hasWorkspace ? openWorkspace : undefined}
      agentCapabilities={agentCapabilities}
      agentModel={agentModel}
      attention={usageReadings.level !== "calm"}
      usageSlot={usageReadings.empty ? undefined : <UsageReadings readings={usageReadings} />}
      usageSummary={<UsageSummary readings={usageReadings} />}
      conversation={
        conversationActions
          ? {
              title: conversationActions.title || t("newChat"),
              status: conversationActions.work_status ?? null,
              actions: (close, phone) => (
                <OpenConversationActions
                  key={conversationActions.id}
                  conversation={conversationActions}
                  onRename={conversationDialogs.rename}
                  onShare={conversationDialogs.share}
                  onDone={close}
                  phone={phone}
                />
              ),
            }
          : undefined
      }
    />
  );
  // The composer floats over the transcript, which means the scroll area must
  // end where the dock begins or the last message hides behind it. The dock's height is not a constant - attachments,
  // banners and a growing textarea all change it - so it is measured.
  // A callback ref rather than `useRef`, because the portal has to re-render once
  // the node exists: a ref object mutating tells React nothing.
  // The agent's own checklist, folded out of the planning calls the transcript
  // already carries - nothing streams a plan frame. Memoized because the fold walks
  // every message and this component re-renders on every streaming delta.
  const plan = useMemo(() => dockedPlan(messages), [messages]);
  const [homeHintsSlot, setHomeHintsSlot] = useState<HTMLDivElement | null>(null);
  const [attachmentSlot, setAttachmentSlot] = useState<HTMLDivElement | null>(null);
  // One portal host: floating in the main chat, composer-mounted in embedded chats.
  const [filesSlot, setFilesSlot] = useState<HTMLSpanElement | null>(null);
  const callReady = offerCall && readiness?.available === true;
  const callShown = offerCall && (readiness !== null || readinessFailed);
  // The main chat's `+` menu offers the call as a row: a call, or - for somebody
  // who can turn calls on - a muted row saying how, which opens the Voice card.
  // Nobody else is shown a call they cannot make.
  const callLabel = t("input.callAgent", { agent: callAgent?.name ?? t("rail.agent") });
  const menuCall: ComposerCall | undefined =
    !mainChat || onCall
      ? undefined
      : callReady
        ? { label: callLabel, run: startCall, disabled: isProcessing || readOnly }
        : readiness?.unavailable && agentCallsHref
          ? {
              label: callLabel,
              off: t("input.callOff"),
              run: () => router.push(agentCallsHref),
            }
          : undefined;
  // Hidden, not unmounted, during a call: the pill holds its controls, and focus
  // comes back here when it ends.
  const callButton = (
    <span ref={callButtonRef} className={onCall ? "hidden" : "contents"}>
      <VoiceCallButton
        readiness={readiness}
        failed={readinessFailed}
        disabled={isProcessing || readOnly}
        onStart={startCall}
        setUpHref={agentCallsHref}
        prominent={callReady}
        publishedOnly={testingDraft}
      />
    </span>
  );
  const configuredHome = useChatHomeOptions();
  const homeOptions = mainChat ? configuredHome : DEFAULT_CHAT_HOME;
  // Until the person's home options load, the Inbox line is a skeleton rather
  // than nothing: whichever way they turn out, the composer does not move.
  const homePending = useConsolePresentation().pending;
  const loadingControls = !onCall && checkingLayout && isLoadingConversation;
  // The composer stands in its final shape from the first frame and only takes
  // no input until the chat and the reader's access to it are known.
  const settling = loadingControls || (!onCall && accessState === "checking");
  const composerRoom = room ?? (checkingLayout ? targetRoom : undefined);
  const roomComposer = inRoom || openingRoom;
  const showWorkspaceHome =
    !compact &&
    !inRoom &&
    messages.length === 0 &&
    voice.call.phase === "idle" &&
    !isLoadingConversation;
  useLayoutEffect(() => {
    const box = dockRef.current?.querySelector<HTMLElement>(".composer-box");
    if (!showWorkspaceHome && box) glideComposer(box);
  }, [dockRef, showWorkspaceHome]);
  const showDailyBriefing = showWorkspaceHome && mainChat && !emptyState && !conversationId;
  const composeSuggestion = (text: string) => setIncoming({ id: Date.now(), files: [], text });
  const contentRail = cn(
    "mx-auto w-full",
    compact ? "px-3" : mainChat ? "chat-content-rail" : "max-w-5xl px-2 sm:px-4",
    (inRoom || openingRoom) && "chat-room-rail",
  );
  const tint: (React.CSSProperties & { "--chat-agent": string }) | undefined =
    !inRoom && callAgent && mainChat && phoneLayout
      ? { "--chat-agent": blobLook(callAgent.slug, callAgent.avatar_color).body }
      : undefined;
  const surface = (
    <div
      style={tint}
      className="chat-surface @container/sources-layout relative flex h-full min-h-0 w-full overflow-hidden"
    >
      <MentionShareDialog people={peopleMentions.question} onAnswer={peopleMentions.answer} />
      <div
        style={{ containerName: "browser-layout visual-layout" }}
        className="@container/browser-layout relative flex h-full min-h-0 min-w-0 flex-1"
      >
        {/* The column no longer carries the width. The scroller does, and the
          content is centred inside it - so the scrollbar sits at the edge of the
          pane where a scrollbar belongs, rather than a hundred pixels to the
          right of the text with white on both sides of it. */}
        {/* `@container/chat`: the turn rail sits in the column's left margin, so it
          shows only while the column is wide enough to have one beside the
          centred transcript - not at a window width, which says nothing about
          a column narrowed by the sidebar and the conversation list. */}
        <div
          ref={roomDropArea}
          className={cn(
            "@container/chat relative flex h-full min-w-0 flex-1 flex-col",
            showWorkspaceHome && "chat-home-column overflow-y-auto",
            showDailyBriefing && "chat-home-timeline",
          )}
        >
          {mainChat && !viewOnly && !accessState && !inRoom && !loadingControls && (
            <div
              className="chat-floating-controls"
              data-chat-floating-controls
              data-in-bar={menuInBar || undefined}
            >
              <span ref={setFilesSlot} data-chat-files className="contents" />
              {!menuInBar && <div className="chat-floating-settings">{chatMenu(true)}</div>}
            </div>
          )}
          {menuInBar &&
            !loadingControls &&
            barSlot &&
            !viewOnly &&
            !accessState &&
            !inRoom &&
            createPortal(chatMenu(true), barSlot)}
          {conversationDialogs.dialogs}
          {showJumps && <TurnRail entries={railEntries} />}
          <BrowserPanelAutoOpen browses={browses} />
          {!compact && !headerRoom && (openingRoom || (inRoom && loadingRooms)) && (
            <RoomHeaderSkeleton phoneBar={menuInBar ? barSlot : null} />
          )}
          {headerRoom && !compact && (
            <RoomHeader
              key={headerRoom.id}
              phoneBar={menuInBar ? barSlot : null}
              room={headerRoom}
              present={room ? present : []}
              agents={room ? roomAgents(messages, knownAgents, roomParticipants) : []}
            />
          )}
          {room && !compact && (
            <div className="shrink-0 max-md:has-[[data-room-keeps]]:mt-14">
              {menuInBar && <RoomKeepsLine room={room} />}
              <RoomCallPanel room={room} />
              <RoomCatchUp key={room.id} room={room} />
            </div>
          )}
          {keeps.dialogs}
          {room && askedReaders && (
            <ReadersDialog
              roomId={room.id}
              writtenAt={askedReaders.timestamp.getTime()}
              authorId={askedReaders.sender?.user_id}
              myId={authUser?.id}
              onClose={() => setAskedReaders(null)}
            />
          )}
          <div
            ref={bindScroller}
            data-chat-scroller
            className={cn(
              "flex-1 scrollbar-thin [scrollbar-gutter:stable_both-edges] overflow-y-auto [overflow-anchor:none]",
              showWorkspaceHome && "flex-none overflow-visible pb-0!",
            )}
            style={{
              // In the page the transcript fades out as it reaches the glass
              // composer, so nothing sharp is ever behind it: a backdrop blur is
              // drawn by the GPU and is not always drawn - a screen capture, a
              // throttled tab - and without it the words under the box read
              // through it, crisp, beside the placeholder.
              ...(compact || messages.length === 0
                ? {}
                : {
                    maskImage:
                      "linear-gradient(to bottom, #000 calc(100% - var(--chat-dock-height, 0px) - 8px), transparent calc(100% - max(0px, var(--chat-dock-height, 0px) - 32px)))",
                  }),
            }}
          >
            <div
              ref={transcriptRef}
              data-transcript
              data-main-transcript={mainChat || undefined}
              aria-busy={isLoadingConversation || undefined}
              data-room-transcript={inRoom || openingRoom || undefined}
              className={cn(
                contentRail,
                compact ? "py-3 text-sm" : "py-4 sm:py-6",
                inRoom && !messages.length && !isLoadingConversation && "h-full",
                // A short room stands on the composer, where the next words will be.
                inRoom && messages.length > 0 && "flex min-h-full flex-col justify-end",
              )}
            >
              {/* Who else has this chat open, held at the top while the transcript scrolls:
                a project's chat is several people's at once. */}
              {/* A room's header says who is here instead. */}
              {conversationId && !compact && !inRoom && !isLoadingConversation && (
                <ChatRoomBar
                  present={present}
                  meId={authUser?.id}
                  className="sticky top-2 z-20 mb-3"
                />
              )}
              {isLoadingConversation ? (
                <ConversationSkeleton />
              ) : messages.length === 0 && voice.call.phase === "idle" ? (
                <div
                  className={cn(
                    "flex h-full items-center",
                    !inRoom && !emptyState && "chat-empty-state",
                  )}
                >
                  {/* A room is people's: no greeting from an agent, and nothing to ask one. */}
                  {inRoom ? (
                    <div className="mx-auto my-auto w-full max-w-sm px-3 text-center">
                      <EmptyIllustration
                        icon={MessagesSquare}
                        className="mb-2 max-h-[14dvh] [@media(max-height:500px)]:hidden"
                      />
                      <h2 className="line-clamp-2 text-base font-semibold tracking-tight wrap-anywhere">
                        {room?.name}
                      </h2>
                      <p className="text-muted-foreground mt-1.5 text-sm text-balance">
                        {t("roomEmpty")}
                      </p>
                    </div>
                  ) : emptyState ? (
                    emptyState((picked) => sendMessage(picked))
                  ) : (
                    <ChatEmptyState
                      showSuggestions={!drafting && (homePending || homeOptions.starters)}
                      startersPending={homePending}
                      showGreeting={homeOptions.greeting}
                      showDiscoveryHints={homeOptions.feature_hints}
                      suggestionsSlot={!compact ? homeHintsSlot : undefined}
                      onPick={
                        showDailyBriefing ? composeSuggestion : (picked) => sendMessage(picked)
                      }
                    />
                  )}
                </div>
              ) : (
                <>
                  {hasEarlierMessages && (
                    <button
                      type="button"
                      className="text-muted-foreground hover:text-foreground mx-auto block px-4 py-2 text-sm"
                      disabled={isLoadingEarlier}
                      onClick={() => void loadEarlierMessages()}
                    >
                      {t("loadEarlierMessages")}
                    </button>
                  )}
                  {room && !compact && !hasEarlierMessages && <RoomIntro room={room} />}
                  {earlierThreads.map(([id, replies]) => (
                    <button
                      key={id}
                      type="button"
                      className="text-muted-foreground hover:text-foreground hover:bg-muted/60 mb-2 block w-full truncate rounded-lg px-3 py-2 text-left text-sm"
                      disabled={isLoadingEarlier}
                      onClick={() => {
                        lastRootPage.current = null;
                        setOpenThread({ conversationId, rootId: id });
                        showThread();
                      }}
                    >
                      {t("thread.title")} · {replies[0]?.replyTo?.excerpt}
                    </button>
                  ))}
                  {forkedFrom && onOpenForkSource && (
                    <ForkedFrom origin={forkedFrom} onOpen={onOpenForkSource} />
                  )}
                  <QuestionInteractionContext value={questionInteraction}>
                    <RoomThreadsContext value={roomThreads}>
                      <ReaderContext value={allowReader ? reader : null}>
                        <TurnList
                          messages={transcript}
                          delegations={delegations}
                          onRegenerate={onRegenerate}
                          onFork={onFork}
                          forkingMessageId={forkingMessageId}
                          pins={pins}
                        />
                      </ReaderContext>
                    </RoomThreadsContext>
                  </QuestionInteractionContext>
                </>
              )}
              {/* After the transcript, not inside it: a delegation is a second agent's
                conversation happening inside one turn of this one, and it can still be
                streaming when the turn it belongs to has already answered. */}
              <DelegationPanels
                delegations={delegations}
                agents={knownAgents}
                parent={knownAgents.find((agent) => agent.id === delegatingAgentId)}
                settled={!isProcessing}
                conversation={isProcessing}
              />
              {/* The call, as it happens: live captions inside the turns being
                spoken, the approval card, and the summary when it ends. */}
              <VoiceCallFeed
                session={voice}
                agentName={callAgent?.name ?? t("rail.agent")}
                agent={callAgent}
                canDecide={can(Perm.approvalsDecide)}
                hidden={savedTurns}
                onCallAgain={startCall}
                onContinueInText={endForText}
                // As the message it becomes once saved, so the saved one takes its
                // place without the turn moving, restyling or changing colour.
                renderTurn={(turn) => (
                  <MessageItem
                    message={{
                      id: `voice-${turn.turnId}`,
                      role: turn.role === "user" ? "user" : "assistant",
                      // While it is spoken, the last words are the ones still in doubt.
                      content:
                        turn.role === "user"
                          ? turn.text.slice(0, turn.settledLength).trimEnd()
                          : turn.text,
                      speaking:
                        turn.role === "user" && turn.live
                          ? { unsettled: turn.text.slice(turn.settledLength).trim() }
                          : undefined,
                      timestamp: callStartedAt,
                      turnId: turn.turnId,
                      agentId: turn.role === "user" ? undefined : callAgent?.id,
                      isStreaming: turn.role !== "user" && turn.live,
                    }}
                    agent={turn.role === "user" ? undefined : callAgent}
                    agents={knownAgents}
                  />
                )}
                // The agent's message, thinking - where its spoken answer will be.
                renderThinking={() => (
                  <MessageItem
                    message={{
                      id: "voice-thinking",
                      role: "assistant",
                      content: "",
                      timestamp: callStartedAt,
                      agentId: callAgent?.id,
                      isStreaming: true,
                    }}
                    agent={callAgent}
                    agents={knownAgents}
                  />
                )}
              />
              {/* What is typed while the agent works waits where it will land. */}
              {messages.length > 0 && !isLoadingConversation && queue}
              <div ref={sentTurnSpacerRef} aria-hidden className="pointer-events-none" />
            </div>
          </div>
          {/* The floating dock: banners, the composer, the caption. Over the
            transcript, not under it. `pointer-events-none` on the wrapper so
            the transparent gutters beside the column do not swallow clicks and
            the scrollbar's bottom stays draggable; each child takes its own
            pointer-events back. */}
          {/* z-20: a message avatar carries z-10 of its own, and without a higher
            index here it rides over the composer instead of passing behind
            it - which, now that the composer is opaque, is the difference
            between a message sliding under the dock and one drawn on top of
            it. */}
          {/* Opaque under the composer: the transcript would otherwise show through
            the gutter under the box, behind the disclaimer, as a line of text cut
            in half. The whole dock in the narrow column; in the page, the
            column the composer sits in, so the gutters beside it stay clear. */}
          <div
            ref={dockRef}
            data-chat-dock
            onMouseDownCapture={(event) => {
              // Keep the keyboard and caret while tapping Send or attachment
              // actions. Menus manage their own focus after their click.
              if (
                document.activeElement?.getAttribute("contenteditable") === "true" &&
                event.target instanceof Element &&
                event.target.closest("button")
              )
                event.preventDefault();
            }}
            className={cn(
              "pointer-events-none inset-x-0 bottom-0 z-20",
              showWorkspaceHome ? "relative shrink-0" : "absolute",
              compact && "bg-background",
            )}
          >
            {allowReader && <AnswerReader key={conversationId ?? "new"} ref={reader} />}
            {/* Floating decisions must not resize the measured dock or shift the transcript. */}
            {onResumeDecisions && !inRoom && (
              <div
                data-chat-approval-overlay
                className="absolute inset-x-0 bottom-full mx-(--chat-scroll-gutter) pb-2"
              >
                <div className={contentRail}>
                  <div className="chat-composer-width">
                    <ApprovalDock
                      key={conversationId ?? "new"}
                      approval={pendingApproval ?? null}
                      onDecisions={onResumeDecisions}
                      mayRemember={mayRememberApproval}
                      disabled={readOnly || !isConnected || isStopping}
                    />
                  </div>
                </div>
              </div>
            )}
            {behindLatest &&
              onJumpToLatest &&
              !(pendingApproval && onResumeDecisions && !inRoom) && (
                <JumpToLatest
                  latest={transcript.at(-1)}
                  agent={agentNames.get(transcript.at(-1)?.agentId ?? "")}
                  onJump={onJumpToLatest}
                />
              )}
            <div data-chat-composer-region className="mx-(--chat-scroll-gutter)">
              {/* Findings sit beside the composer. */}
              {conversationId && !compact && (
                <div className={cn(contentRail, "pointer-events-auto")}>
                  <OutcomeCards
                    conversationId={conversationId}
                    className="chat-composer-width max-h-40 overflow-y-auto overscroll-contain pb-2 max-md:max-h-[45dvh]"
                  />
                </div>
              )}
              {personalGaps.length > 0 && (
                <div
                  className={cn(contentRail, "chat-composer-suggestions pointer-events-auto pb-2")}
                >
                  <ConnectServicesCard gaps={personalGaps} />
                </div>
              )}
              {pendingConnection && onConnectionResponse && (
                <div className={cn(contentRail, "pointer-events-auto pb-2")}>
                  <ConnectAccountPrompt
                    request={pendingConnection}
                    disabled={readOnly || !isConnected || isStopping}
                    onRespond={onConnectionResponse}
                  />
                </div>
              )}
              <div
                className={cn(
                  contentRail,
                  "pointer-events-auto",
                  // Glass in the page: the answer scrolls on behind the composer,
                  // blurred, and the strip fades to the page by the caption under it
                  // so no line of text is ever cut in half behind the words.
                  compact
                    ? "pt-1 pb-1.5"
                    : "bg-[linear-gradient(to_bottom,transparent_30%,var(--color-background)_62%)] pb-2 sm:pb-4",
                )}
              >
                <InterruptedNotice lost={answerLost} onAskAgain={onAskAgain} />
                <CompactionNotice compacting={compacting} impossible={compactionImpossible} />
                {sandboxPreparing && <SandboxPreparingNotice />}
                {/* A chat with nothing in it yet has no conversation to wait in. */}
                {messages.length === 0 && queue}
                {/* The checklist the agent is working to. Here rather than in the
                transcript because a plan is written in one turn and worked through
                over the next several: as a step it scrolls away under the work it
                describes, and what somebody wants is where the agent is now. */}
                {showWorkspaceHome && !emptyState && !mainChat && (
                  <div
                    ref={setHomeHintsSlot}
                    className="chat-home-starters chat-composer-suggestions mb-4 empty:hidden"
                  />
                )}
                {/* On a phone the composer starts where it stays, at the bottom,
                    so the starters sit over it rather than under it. */}
                {showDailyBriefing && phoneLayout && (
                  <div
                    ref={setHomeHintsSlot}
                    data-chat-home-secondary
                    className="chat-home-starters chat-home-hints chat-composer-width mb-3 empty:hidden"
                  />
                )}
                <PlanStrip plan={plan} live={isProcessing} />
                {absent && absent.roomId === room?.id && (
                  <RoomMentionInvite {...absent} onDone={onAbsentDone} />
                )}
                {relay && <RoomWorkBar holder={relay.holder} next={relay.next} />}
                {/* Right over the box the reply is written in, where a messenger says it. */}
                <TypingIndicator
                  people={typing}
                  answering={inRoom && !relay ? answering(messages, knownAgents) : undefined}
                />
                {/* `@container`, so the composer and the line under it change shape
                on their own width rather than on the window's. They are not the
                same question: at 900px with the conversation list open this box
                is 360px wide, and a viewport breakpoint showed a reading there
                that had nowhere to go. */}
                {!settling && (viewOnly || accessState) && accessState !== "checking" && !onCall ? (
                  <ConversationAccessNotice
                    state={accessState ?? "view"}
                    onRetry={onRetryAccess}
                    continuing={forkingMessageId != null}
                    onContinue={
                      accessState === "routine" && onFork && latestRoutineAnswer
                        ? () => void onFork(latestRoutineAnswer.id)
                        : undefined
                    }
                  />
                ) : (
                  <div className="@container">
                    {/* While a call is on, the composer does not change: the call is one
                  pill floating above it, so the chat stays the chat and a draft
                  and its attachments are still there when the call ends. */}
                    <div className="relative">
                      <FloatingPill
                        embedded={mainChat}
                        wide={onCall}
                        pill={
                          onCall
                            ? {
                                key: "call",
                                node: (
                                  <VoiceCallBar
                                    subtle={mainChat}
                                    pill
                                    session={voice}
                                    agentName={callAgent?.name ?? t("rail.agent")}
                                    avatar={
                                      callAgent ? (
                                        <AgentAvatar
                                          agentId={callAgent.id}
                                          slug={callAgent.slug}
                                          hasAvatar={callAgent.has_avatar}
                                          colorSlot={callAgent.avatar_color}
                                          size="md"
                                          className="rounded-full"
                                        />
                                      ) : undefined
                                    }
                                    canDecide={can(Perm.approvalsDecide)}
                                    onShowApproval={showVoiceApproval}
                                  />
                                ),
                              }
                            : minimalComposer
                              ? null
                              : recordingPill
                        }
                      />
                      <div>
                        {!settling && aboveComposer}
                        {!readOnly && !onCall && !inRoom && (
                          <NextSteps steps={nextSteps} onPick={(step) => sendMessage(step)} />
                        )}
                        {callAgent?.personal_model_key && !roomComposer && !settling && (
                          <PersonalModelConnection
                            key={selectedAgentId}
                            agentId={selectedAgentId}
                          />
                        )}
                        <DictationStrip
                          hint={composerStrip}
                          placement="above"
                          detached={minimalComposer}
                        />
                        {/* What a new chat has waiting, on a strip the box rises over. */}
                        {showDailyBriefing &&
                          (homePending ? (
                            <ChatHomeInboxSkeleton />
                          ) : homeOptions.inbox ? (
                            <ChatHomeInbox
                              agentId={selectedAgentId}
                              onDiscuss={composeSuggestion}
                            />
                          ) : (
                            <ChatHomeInboxReserve />
                          ))}
                        <div
                          data-tour="chat-composer"
                          data-keyboard-anchor
                          aria-busy={settling || undefined}
                          className={cn(
                            "panel composer-box chat-composer-width focus-within:border-foreground/20 rounded-2xl transition-colors",
                            // Waiting a moment is not being refused: nothing dims and comes back.
                            settling &&
                              "[&_.composer-editor]:cursor-text [&_.composer-editor]:opacity-100 [&_button:disabled]:opacity-100",
                            composerStrip !== null && !minimalComposer && "rounded-t-none",
                          )}
                        >
                          {minimalComposer && (
                            <div data-chat-dictation>
                              <FloatingPill embedded pill={onCall ? null : recordingPill} />
                            </div>
                          )}
                          <div ref={setAttachmentSlot} />
                          {!agentFixed && (
                            <ChatProjectPicker
                              open={projectDialog}
                              onOpenChange={setProjectDialog}
                            />
                          )}
                          <div
                            className={cn(
                              "chat-composer-body px-3 pt-1 pb-0.5",
                              !compact && "sm:px-4 sm:pb-1",
                              !compact &&
                                !roomComposer &&
                                (showDailyBriefing ? "sm:pt-3" : "sm:pt-4"),
                            )}
                          >
                            {isArchived && (
                              <p className="text-muted-foreground pb-2 text-center font-mono text-xs tracking-wider uppercase">
                                {t("conversationArchived")}
                              </p>
                            )}
                            {/* One row of actions under the text, the same at every
                          level of every limit: attach and who answers on the left;
                          files, settings, the microphone and send on the right. A
                          limit near its end changes an icon's colour and never
                          costs the row a button. */}
                            <AiConsentGate inRoom={inRoom}>
                              <ChatInput
                                containerProjectId={
                                  chatProject?.backend === "service" ? chatProject.id : null
                                }
                                containerConversationId={
                                  !chatProject &&
                                  workspace?.backend === "service" &&
                                  workspace.scope === "conversation"
                                    ? conversationId
                                    : null
                                }
                                composerDraft={composerDraft}
                                autoFocus={
                                  !compact && !onCall && !(showDailyBriefing && phoneLayout)
                                }
                                focusRequest={composerFocusRequest}
                                missingRecipient={missingRecipient}
                                undoScope={`${activeOrgId}:${conversationId === createdId ? "" : (conversationId ?? "")}`}
                                onSend={sendMessage}
                                // Mentions address the agent the thread is talking to -
                                // in a fixed window (the test panel, the Architect) the
                                // scope's own selection holds it.
                                agentId={inRoom ? null : delegatingAgentId}
                                mentionsFromDraft={testingDraft}
                                agentName={inRoom ? undefined : callAgent?.name}
                                placeholder={
                                  roomComposer
                                    ? composerRoom?.direct
                                      ? t("room.directPlaceholder", {
                                          name: composerRoom.direct.name,
                                        })
                                      : t("room.placeholder", {
                                          name: composerRoom?.name ?? "none",
                                        })
                                    : undefined
                                }
                                roomMentions={roomComposer}
                                roomAgent={roomAgent}
                                roomConsentRequired={
                                  needsRoomConsent
                                    ? (mentions) => askedAgent(mentions, undefined) !== undefined
                                    : undefined
                                }
                                roomId={inRoom ? (conversationId ?? undefined) : undefined}
                                roomTools={roomComposer && !compact}
                                dropArea={threadRoot ? roomDropArea : undefined}
                                disabled={
                                  isStopping ||
                                  isLoadingConversation ||
                                  (!isConnected && !keepsOutbox) ||
                                  readOnly ||
                                  onCall ||
                                  // A room's call waits for whoever asked; the
                                  // rest of the room keeps talking meanwhile.
                                  (!!pendingApproval && !inRoom)
                                }
                                isProcessing={isProcessing}
                                canStop={
                                  isStopping ||
                                  canStopParked ||
                                  isProcessing ||
                                  !!pendingApproval ||
                                  !!pendingQuestions?.length ||
                                  !!pendingConnection
                                }
                                answered={endedWithAnswer(messages.at(-1))}
                                onStop={onStop}
                                stopDisabled={isStopping}
                                isFollowingOtherTurn={isFollowingOtherTurn}
                                slashContext={slashContext}
                                commands={slashCommands}
                                attachmentSlot={attachmentSlot}
                                incoming={incoming}
                                onTyping={onTyping}
                                onDraftChange={setDrafting}
                                offline={!isConnected}
                                // A room names its people and its agents: no project
                                // and no share is reached from it (#3902).
                                projects={inRoom ? undefined : projectMentions.items}
                                onPickProject={projectMentions.pick}
                                people={peopleMentions.items}
                                loadingPeople={peopleMentions.isLoading}
                                onMentionOpenChange={setMainPalette}
                                participants={participants}
                                confirmMentions={inRoom ? undefined : peopleMentions.confirm}
                                mic={mic}
                                onListeningChange={onListeningChange}
                                dictation={{
                                  engine,
                                  state: dictationState,
                                  actions: dictationActions,
                                }}
                                dictateNow={dictateNow}
                                onDictateStarted={clearIntent}
                                controlsSlot={
                                  inRoom || (mainChat && phoneLayout) ? null : (
                                    <>
                                      {(mainChat || !agentFixed) && (
                                        <AgentPicker settling={settling} />
                                      )}
                                      {!minimalComposer && (
                                        <ChatApprovalSelector
                                          askAllLocked={askAllLocked}
                                          onChange={onApprovalModeChange}
                                          disabled={isProcessing || readOnly}
                                        />
                                      )}
                                    </>
                                  )
                                }
                                onProject={
                                  agentFixed || conversationId
                                    ? undefined
                                    : () => setProjectDialog("pick")
                                }
                                projectPanel={(close) => (
                                  <ChatProjectPanel
                                    onClose={close}
                                    onCreate={() => setProjectDialog("create")}
                                  />
                                )}
                                project={
                                  chatProject && {
                                    name: chatProject.name,
                                    open: () => router.push(ROUTES.PROJECT_DETAIL(chatProject.id)),
                                  }
                                }
                                call={inRoom ? undefined : menuCall}
                                phoneRows={
                                  inRoom ? undefined : mainChat && phoneLayout ? (
                                    <>
                                      <ComposerModel
                                        inMenu
                                        onModelProfileChange={onModelProfileChange}
                                      />
                                      <ChatApprovalSelector
                                        inMenu
                                        askAllLocked={askAllLocked}
                                        onChange={onApprovalModeChange}
                                        disabled={isProcessing || readOnly}
                                      />
                                    </>
                                  ) : minimalComposer ? undefined : (
                                    <>
                                      {!agentFixed && !mainChat && (
                                        <ActionSheetRow icon={Bot} label={t("rail.agent")}>
                                          <AgentPicker />
                                        </ActionSheetRow>
                                      )}
                                      {offerCall && !onCall && (
                                        <ActionSheetRow
                                          icon={PhoneCall}
                                          label={t("input.callAgent", {
                                            agent: callAgent?.name ?? t("rail.agent"),
                                          })}
                                        >
                                          <VoiceCallButton
                                            readiness={readiness}
                                            failed={readinessFailed}
                                            disabled={isProcessing || readOnly}
                                            onStart={startCall}
                                            setUpHref={agentCallsHref}
                                            publishedOnly={testingDraft}
                                          />
                                        </ActionSheetRow>
                                      )}
                                      {!mainChat && (
                                        <ActionSheetRow
                                          icon={SlidersHorizontal}
                                          label={t("input.modelAndApprovals")}
                                        >
                                          <ChatControls
                                            onModelProfileChange={onModelProfileChange}
                                            onApprovalModeChange={onApprovalModeChange}
                                            agentModel={agentModel}
                                            agentCapabilities={agentCapabilities}
                                          />
                                        </ActionSheetRow>
                                      )}
                                      {!mainChat && (
                                        <ActionSheetRow icon={Gauge} label={t("input.contextUsed")}>
                                          <UsageMeter
                                            usage={lastUsage}
                                            workspace={workspace}
                                            total={conversationCost}
                                            contextWindow={contextWindow}
                                          />
                                        </ActionSheetRow>
                                      )}
                                    </>
                                  )
                                }
                                actionsSlot={
                                  inRoom ? undefined : mainChat ? (
                                    phoneLayout ? (
                                      onCall && callButton
                                    ) : (
                                      <>
                                        <ComposerModel
                                          onModelProfileChange={onModelProfileChange}
                                        />
                                        <div className="contents" data-chat-approval>
                                          <ChatApprovalSelector
                                            iconOnly
                                            askAllLocked={askAllLocked}
                                            tour="chat-approval-mode"
                                            onChange={onApprovalModeChange}
                                            disabled={isProcessing || readOnly}
                                          />
                                        </div>
                                        <span className="contents">
                                          <div data-chat-actions>{chatMenu(false)}</div>
                                          {/* The call stands in Send's place, as one that can
                                      start or one that says why it cannot - except
                                      during the call, when it waits here, hidden, for
                                      focus to come back to. */}
                                          {onCall && callButton}
                                        </span>
                                      </>
                                    )
                                  ) : architect ? (
                                    <>
                                      {/* The workspace opens from the ⋯; its button
                                    stays mounted, hidden, as the one that opens it. */}
                                      <span data-chat-files ref={setFilesSlot} className="hidden" />
                                      <div className="contents" data-chat-approval>
                                        <ChatApprovalSelector
                                          iconOnly
                                          askAllLocked={askAllLocked}
                                          onChange={onApprovalModeChange}
                                          disabled={isProcessing || readOnly}
                                        />
                                      </div>
                                      <div data-chat-actions>{chatMenu(false)}</div>
                                      {onCall && callButton}
                                    </>
                                  ) : (
                                    <span className="contents max-md:hidden">
                                      {/* Embedded panels keep their viewport-sized controls. */}
                                      <span
                                        data-chat-files
                                        ref={setFilesSlot}
                                        className="hidden lg:contents"
                                      />
                                      <div data-chat-actions>
                                        <ChatControls
                                          usageSlot={
                                            <div className="text-muted-foreground flex items-center gap-2 text-xs">
                                              <span>{t("input.contextUsed")}</span>{" "}
                                              <UsageMeter
                                                key={`${conversationId ?? "new"}:${messages.length === 0}`}
                                                usage={lastUsage}
                                                workspace={workspace}
                                                total={conversationCost}
                                                contextWindow={contextWindow}
                                              />
                                            </div>
                                          }
                                          onModelProfileChange={onModelProfileChange}
                                          onApprovalModeChange={onApprovalModeChange}
                                          agentModel={agentModel}
                                          agentCapabilities={agentCapabilities}
                                        />
                                      </div>
                                      {onCall && callButton}
                                    </span>
                                  )
                                }
                                primaryRing={
                                  mainChat && !inRoom ? (
                                    <UsageRing readings={usageReadings} />
                                  ) : undefined
                                }
                                // Not during a call: the box is closed then, Send with it.
                                // Nor while readiness loads, when the button draws
                                // nothing and the slot would leave no Send at all.
                                idleSlot={
                                  !onCall && !inRoom && (mainChat ? callReady : callShown)
                                    ? callButton
                                    : undefined
                                }
                              />
                            </AiConsentGate>
                          </div>
                        </div>
                      </div>
                    </div>
                    <ComposerStatus isConnected={isConnected} />
                  </div>
                )}
                {showDailyBriefing && !phoneLayout && (
                  <div
                    ref={setHomeHintsSlot}
                    className="chat-home-starters chat-home-hints chat-composer-width mt-3 empty:hidden"
                  />
                )}
              </div>
            </div>
          </div>
        </div>
        <FilePreviewDialog />
        <AttachmentLightbox />
        {/* The browser shares the chat's width; a narrow chat opens it full screen. */}
        <BrowserPanel
          browses={browses}
          onComment={commentOnPage}
          onResume={() => sendMessage(t("browserResumePrompt"))}
        />
        <ChatVisualsPanel contained={compact} />
        <ChatAppPanel agents={agentNames} contained={compact} autoOpen={showRail} />
        <WorkspaceFiles
          beforeFirstMessage={mainChat && (conversationId === null || messages.length === 0)}
          overlay={compact}
          conversationId={conversationId}
          revision={turns}
          defaultItems={workspace?.items}
          attachments={attachments}
          buttonSlot={environmentControls ? null : filesSlot}
          title={room?.name}
          overview={
            compact ? undefined : room ? (
              <ChatOverview>
                <RoomKeepsRows room={room} />
              </ChatOverview>
            ) : (
              <ChatOverview
                agents={knownAgents}
                agentId={answeredBy ?? selectedAgentId}
                cost={<UsageSummary readings={usageReadings} />}
              />
            )
          }
        />
        {environmentControls && (
          <ConversationEnvironments
            key={`${conversationId}:${environmentControls.agentId}:${environmentControls.target}`}
            conversationId={conversationId}
            hasMessages={messages.length > 0}
            agentId={environmentControls.agentId}
            panels={environmentControls.panels}
            browses={browses}
            activity={workspaceActivity}
            target={environmentControls.target}
            localDesktop={environmentControls.localDesktop}
            localUnavailable={
              messages.at(-1)?.runFailed ? localDesktopDisconnect(messages.at(-1)?.runError) : null
            }
            buttonSlot={filesSlot}
          />
        )}
        {room && !compact && <RoomKeepsPanel room={room} />}
        <VisualWorkspaceSlot />
      </div>
      {/* Docked panels must be direct children of the chat row: both the percentage
          width and pointer resize measure that parent. Embedded Files stays contained. */}
      {roomThreads && threadRoot && (
        <QuestionInteractionContext value={questionInteraction}>
          <RoomThreadPanel
            key={threadKey}
            root={threadRoot}
            typing={typingInThread?.(threadRoot.id)}
            roomAccess={roomThreads}
            replies={roomThreads.replies(threadRoot.id)}
            contained={compact}
            present={presentIds}
            approval={roomApproval}
            onClose={closeThread}
            onAnswer={quoteInThread}
            composer={{
              onSend: (content, fileIds, files, mentions) => {
                sendMessage(content, fileIds, files, mentions, thread);
                quoteInThread(undefined);
              },
              answering: { to: quoted ?? null, cancel: () => quoteInThread(undefined) },
              roomId: conversationId ?? undefined,
              roomMentions: true,
              roomAgent: thread?.agentId ? { id: thread.agentId, answers: true } : roomAgent,
              roomConsentRequired: needsRoomConsent
                ? (mentions) => askedAgent(mentions, thread) !== undefined
                : undefined,
              undoScope: threadKey,
              threadDraft: threadDrafts.byRoot[threadRoot.id],
              onThreadClose: (draft) =>
                setThreadDrafts((saved) => {
                  if (
                    saved.scope !== draftScope ||
                    (!draft.text && !draft.attachments?.length && !saved.byRoot[threadRoot.id])
                  )
                    return saved;
                  const { [threadRoot.id]: _previous, ...rest } = saved.byRoot;
                  return {
                    scope: draftScope,
                    byRoot:
                      draft.text || draft.attachments?.length
                        ? { ...rest, [threadRoot.id]: draft }
                        : rest,
                  };
                }),
              placeholder: t("thread.placeholder"),
              disabled: isLoadingConversation || (!isConnected && !keepsOutbox) || readOnly,
              onTyping: () => onTyping(threadRoot.id),
              offline: !isConnected,
              people: peopleMentions.items,
              loadingPeople: peopleMentions.isLoading,
              onMentionOpenChange: setThreadPalette,
              participants,
            }}
          />
        </QuestionInteractionContext>
      )}
      <SourcesPanel contained={compact} conversationId={conversationId} />
    </div>
  );
  // Revisions in a thread may refer to a visual on the main line.
  return (
    <ConversationVisualsProvider
      messages={messages}
      conversationId={conversationId}
      onReport={onVisualReport}
      onCompose={(text) => setIncoming({ id: Date.now(), files: [], text })}
      onSend={readOnly || inRoom ? undefined : (text) => sendMessage(text)}
      roomSendFor={
        !inRoom || readOnly
          ? undefined
          : (call) => {
              // Tool ids can recur. Resolve the actual drawing's message, never a
              // recipient or thread named by the embedded document.
              const origin = messages.find(
                (message) => message.role === "assistant" && message.toolCalls?.includes(call),
              );
              const agent = participants.find((item) => item.id === origin?.agentId);
              if (!origin || !agent) return undefined;
              const thread = origin.replyTo
                ? {
                    root: { ...origin.replyTo, quoted: undefined },
                    agentId: origin.replyTo.agentId,
                  }
                : undefined;
              return (text) => sendMessage(text, undefined, undefined, [agent], thread);
            }
      }
    >
      <LiveBrowsesProvider value={{ browses, onComment: commentOnPage }}>
        <RoomPreviewPreferences scope={draftScope}>{surface}</RoomPreviewPreferences>
      </LiveBrowsesProvider>
    </ConversationVisualsProvider>
  );
}

function RoomHeaderSkeleton({ phoneBar }: { phoneBar: HTMLElement | null }) {
  if (phoneBar) {
    return createPortal(
      <div aria-hidden className="flex h-11 min-w-0 flex-col items-center justify-center gap-2">
        <div className="bg-foreground/10 h-3 w-28 max-w-full rounded-full" />
        <div className="bg-foreground/6 h-2.5 w-12 rounded-full" />
      </div>,
      phoneBar,
    );
  }
  return (
    <div
      aria-hidden
      className="border-border flex shrink-0 items-center gap-2 border-b px-3 py-3 sm:px-6"
    >
      <div className="bg-control size-9 rounded-xl" />
      <div className="space-y-2">
        <div className="bg-foreground/10 h-3 w-28 rounded-full" />
        <div className="bg-foreground/6 h-2.5 w-44 rounded-full" />
      </div>
    </div>
  );
}

function ConversationSkeleton() {
  return (
    <div aria-hidden className="space-y-6 motion-safe:animate-pulse">
      {["w-3/5", "w-2/5", "w-1/2"].map((width) => (
        <div key={width} className="flex items-start gap-2">
          <div className="bg-foreground/8 size-9 shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-3 pt-1">
            <div className="bg-foreground/10 h-3 w-24 rounded-full" />
            <div className={cn("bg-foreground/6 h-3 rounded-full", width)} />
          </div>
        </div>
      ))}
    </div>
  );
}
