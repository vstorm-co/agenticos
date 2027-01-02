"use client";

import { Spinner } from "@/components/ui/spinner";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useTranslations } from "next-intl";
import {
  ArrowUpRight,
  ArrowUp,
  Plus,
  X,
  Clipboard,
  Mic,
  Quote,
  ShieldCheck,
  Paperclip,
  Pin,
  PinOff,
} from "lucide-react";
import { DocumentIcon as Files } from "@/components/icons/product-icons";

import { toast } from "sonner";
import { QuickAskGreeting } from "./quick-ask-greeting";
import { QuickAskVoice } from "./quick-ask-voice";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { getErrorMessage } from "@/lib/api-error";
import { AttachmentCard, PendingAttachmentCard } from "@/components/chat/attachment-card";
import { useFileDrop } from "@/hooks/use-file-drop";

import { useConversationStore } from "@/stores";
import { useAuthStore } from "@/stores";
import { useTenantId } from "@/hooks/use-organizations";
import { MentionPalette } from "@/components/chat/mention-palette";
import { useMentionables } from "@/hooks/use-mentionables";
import {
  insertMention,
  MAX_MENTIONS,
  mentionAt,
  shortlisted,
  stillMentioned,
  type MentionQuery,
} from "@/lib/mentions";
import type { Mentionable } from "@/types/mention";
import { AgentPicker } from "@/components/chat/agent-picker";
import { FilePreviewDialog } from "@/components/chat/file-preview-dialog";
import { SourcesPanel } from "@/components/chat/sources-panel";
import { BrowserPanel } from "@/components/chat/browser-panel";
import { MessageList } from "@/components/chat/message-list";
import { LiveBrowsesProvider } from "@/components/chat/browser-card";
import { ConversationVisualsProvider } from "@/components/chat/visual-panel";
import { ToolApprovalDialog } from "@/components/chat/tool-approval-dialog";
import { ConnectAccountPrompt } from "@/components/chat/connect-account-prompt";
import { PendingMessages } from "@/components/chat/pending-messages";
import { QuestionPrompt } from "@/components/ui";
import { useReaderScrolledUp } from "@/hooks/use-reader-scrolled-up";
import { useAgentDictation } from "@/hooks/use-agent-dictation";
import { useAuth } from "@/hooks/use-auth";
import { useChanged } from "@/hooks/use-changed";
import { useChat } from "@/hooks/use-chat";
import { useShellEvent } from "@/hooks/use-desktop";
import { publishDesktopActivity } from "@/lib/desktop/readiness";
import {
  hideQuickAsk,
  openInConsole,
  resizeQuickAsk,
  showConsole,
  quickAskPinned,
  setQuickAskPinned,
  setQuickAskPickerOpen,
} from "@/lib/desktop/commands";
import {
  openAccessibilitySettings,
  parseActiveContext,
  takeContextFiles,
  withContext,
  type ActiveContext,
  type ContextPassage,
} from "@/lib/desktop/context";
import { uploadFile, type FileUploadResponse } from "@/lib/file-api";
import { cn } from "@/lib/utils";
import { reportShellFailure, SHELL_EVENTS } from "@/lib/desktop/shell";
import { useAgentSelectionStore } from "@/stores/agent-selection-store";

/** A round button in the panel's header row. */
export const HEADER_BUTTON =
  "text-muted-foreground hover:bg-foreground/8 hover:text-foreground focus-visible:ring-ring grid size-8 shrink-0 place-items-center rounded-full outline-none transition-colors focus-visible:ring-2 disabled:opacity-50 [&_svg]:size-4";
/** The chat composer's own two: a quiet round button, and the one filled one. */
const COMPOSER_BUTTON =
  "text-muted-foreground hover:bg-control hover:text-foreground focus-visible:ring-ring grid size-9 shrink-0 place-items-center rounded-full outline-none transition-colors focus-visible:ring-2 disabled:opacity-40 [&_svg]:size-4";
const PRIMARY_BUTTON =
  "bg-action text-action-foreground hover:bg-action-hover active:bg-action-active focus-visible:ring-ring grid size-9 shrink-0 place-items-center rounded-full outline-none transition-colors focus-visible:ring-2 disabled:opacity-30";

function run(what: string, command: () => Promise<void>) {
  command().catch((error: unknown) => reportShellFailure(what, error));
}

/**
 * Quick ask: a question to any agent from anywhere, in the floating panel the
 * desktop app opens on its global shortcut.
 *
 * It is the console's own chat - the same socket, the same agent picker, the
 * same conversation saved under your name - in a panel that grows with the
 * answer. Enter asks, ⌘↩ (Ctrl+Enter) carries the conversation into the
 * console, ⌘N starts over and Escape puts the panel away.
 *
 * What was in front when it opened - the text selected there, the clipboard,
 * the files selected in Finder - sits under the question as chips. The
 * selection and the files go with the question unless taken off; the
 * clipboard, which can hold anything, only when put on.
 *
 * Push to talk: while its shortcut is held the panel records for the selected
 * agent, and on release the words are written into the question - the agent's
 * own dictation, as the composer's microphone records it.
 */
export interface QuickAskTabState {
  conversationId: string | null;
  title: string;
  processing: boolean;
  agentId: string | null;
}
/** What the workspace puts in the panel's header. */
export interface QuickAskHeader {
  /** The open conversations, where a lone panel has its title. */
  tabs?: ReactNode;
  historyButton?: ReactNode;
  historyPanel?: ReactNode;
}
export function QuickAsk({
  active = true,
  initialConversationId = null,
  tabs,
  historyButton,
  historyPanel,
  historyControl,
  onNewConversation,
  newDisabled = false,
  onTabState,
}: {
  active?: boolean;
  initialConversationId?: string | null;
  historyControl?: ReactNode;
  onNewConversation?: () => void;
  newDisabled?: boolean;
  onTabState?: (state: QuickAskTabState) => void;
} & QuickAskHeader = {}) {
  const t = useTranslations("desktop.quickAsk");
  const account = useAuthStore((s) => s.user?.id);
  const tenant = useTenantId();
  const tInput = useTranslations("chat.input");
  const { isAuthenticated, isLoading } = useAuth();
  const [conversationId, setConversationId] = useState<string | null>(initialConversationId);
  const [question, setQuestion] = useState("");
  const [voiceActive, setVoiceActive] = useState(false);
  const [callSlot, setCallSlot] = useState<HTMLElement | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [pinned, setPinned] = useState(false);
  const [pinBusy, setPinBusy] = useState(true);
  const [files, setFiles] = useState<FileUploadResponse[]>([]);
  const [pendingFiles, setPendingFiles] = useState<{ key: number; name: string; size: number }[]>(
    [],
  );
  const uploadGeneration = useRef(0);
  const nextUpload = useRef(0);
  const uploadCount = useRef(0);
  const { chatMaxUploadSizeMb } = usePublicConfig();
  const tErrors = useTranslations("errors");
  useEffect(() => {
    if (!active) return;
    let alive = true;
    void quickAskPinned()
      .then((value) => {
        if (alive) setPinned(value);
      })
      .catch((error: unknown) => reportShellFailure("reading Quick Ask pin", error))
      .finally(() => {
        if (alive) setPinBusy(false);
      });
    return () => {
      alive = false;
    };
  }, [active]);
  if (useChanged(`${account}:${tenant}:${isAuthenticated}`)) {
    setFiles([]);
    setPendingFiles([]);
  }
  useEffect(() => {
    uploadCount.current = 0;
    uploadGeneration.current += 1;
    return () => {
      uploadGeneration.current += 1;
    };
  }, [account, tenant, isAuthenticated]);
  const panel = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const scrolledUp = useRef(false);
  useReaderScrolledUp(scroller, scrolledUp);
  const {
    messages,
    isProcessing,
    isConnected,
    isStopping,
    isFollowingOtherTurn,
    sendMessage,
    clearMessages,
    stopGeneration,
    browses,
    reportVisual,
    pendingApproval,
    sendResumeDecisions,
    pendingQuestions,
    sendAskUserResponses,
    pendingConnection,
    sendConnectionResponse,
    pendingComputerAccess,
    sendComputerAccessResponse,
    queuedMessages,
    cancelQueued,
    retryQueued,
    clearQueued,
  } = useChat({
    conversationId,
    onConversationCreated: setConversationId,
  });
  // Native folder consent belongs to the main console. Release this turn
  // instead of leaving Quick Ask waiting on a dialog it cannot present.
  useEffect(() => {
    if (pendingComputerAccess) sendComputerAccessResponse(false);
  }, [pendingComputerAccess, sendComputerAccessResponse]);
  // Remembered past the release, so the person still reads why access was refused.
  const [accessRefused, setAccessRefused] = useState(false);
  if (pendingComputerAccess && !accessRefused) setAccessRefused(true);
  const asked = messages.some((message) => message.role === "user");
  const signedOut = !isLoading && !isAuthenticated;
  /** Something is said already, so the transcript stands where the greeting would. */
  const started = asked || !!initialConversationId || queuedMessages?.length > 0;
  useEffect(() => {
    const node = scroller.current;
    if (node && !scrolledUp.current) node.scrollTop = node.scrollHeight;
  }, [messages, pendingApproval, pendingQuestions, pendingConnection, queuedMessages]);

  useEffect(() => {
    if (!active) return;
    const entries =
      !signedOut && conversationId && (isProcessing || pendingQuestions?.length || pendingApproval)
        ? [
            {
              id: conversationId,
              title: pendingQuestions?.length ? t("needsAnswer") : t("thinking"),
              question: !!pendingQuestions?.length,
              path: `/chat?id=${conversationId}`,
              stop_conversation: conversationId,
            },
          ]
        : [];
    void publishDesktopActivity(entries, signedOut ? null : conversationId, {
      user: account,
      organization: tenant,
    }).catch((e: unknown) => reportShellFailure("publishing Quick Ask activity", e));
  }, [
    active,
    conversationId,
    isProcessing,
    pendingQuestions,
    pendingApproval,
    signedOut,
    account,
    tenant,
    t,
  ]);
  useEffect(
    () => () => {
      if (!active) return;
      void publishDesktopActivity([], null).catch((e: unknown) =>
        reportShellFailure("clearing Quick Ask activity", e),
      );
    },
    [active],
  );
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const title =
    messages
      .find((message) => message.role === "user")
      ?.content.trim()
      .slice(0, 70) || t("newConversation");
  useEffect(() => {
    onTabState?.({ conversationId, title, processing: isProcessing, agentId: selectedAgentId });
  }, [conversationId, title, isProcessing, selectedAgentId, onTabState]);
  const mentionMenuId = useId();
  const [picked, setPicked] = useState<Mentionable[]>([]);
  const [mentionQuery, setMentionQuery] = useState<MentionQuery | null>(null);
  const [mentionIndex, setMentionIndex] = useState(0);
  const offered = useMentionables(signedOut ? null : selectedAgentId);
  const offer =
    mentionQuery && selectedAgentId
      ? shortlisted(offered.items, mentionQuery.query)
      : { items: [], more: {} };
  const matches = offer.items;
  const mentions = stillMentioned(question, picked);
  const mentionOpen = active && !signedOut && mentionQuery !== null && selectedAgentId !== null;
  const caretAfterPick = useRef<number | null>(null);
  if (useChanged(selectedAgentId ?? "")) {
    if (picked.length) setPicked([]);
    if (mentionQuery) setMentionQuery(null);
  }
  if (useChanged(`${mentionQuery?.query ?? ""}|${matches.length}`)) setMentionIndex(0);
  useLayoutEffect(() => {
    if (caretAfterPick.current !== null) {
      input.current?.focus();
      input.current?.setSelectionRange(caretAfterPick.current, caretAfterPick.current);
      caretAfterPick.current = null;
    }
  }, [question]);
  const pickMention = (item: Mentionable, query: MentionQuery) => {
    const known = mentions.some((one) => one.id === item.id && one.kind === item.kind);
    if (mentions.length >= MAX_MENTIONS && !known) return;
    const next = insertMention(question, query, item);
    setQuestion(next.text);
    setPicked(known ? mentions : [...mentions, item]);
    caretAfterPick.current = next.caret;
    setMentionQuery(null);
  };

  const dictation = useAgentDictation(signedOut ? null : selectedAgentId);
  const phase = dictation.state.phase;
  const stopDictation = dictation.actions.stop;
  /** Whether the push-to-talk shortcut is down - a release can come before the microphone is open. */
  const held = useRef(false);
  const [noDictation, setNoDictation] = useState(false);
  useShellEvent(SHELL_EVENTS.dictate, (payload) => {
    if (!active) return;
    if (payload === "start") {
      held.current = true;
      input.current?.focus();
      if (dictation.engine !== "server") setNoDictation(true);
      else if (phase === "idle") void dictation.actions.start();
    } else if (payload === "stop") {
      held.current = false;
      stopDictation();
    } else {
      reportShellFailure("an unknown push-to-talk state", payload);
    }
  });
  // Let go while the microphone was still being asked for: stop as it opens.
  useEffect(() => {
    if (phase === "recording" && !held.current) stopDictation();
  }, [phase, stopDictation]);
  useEffect(() => {
    if (!active) {
      held.current = false;
      stopDictation();
    }
  }, [active, stopDictation]);
  // The words, once per transcript, after whatever is already typed.
  const transcript = dictation.state.transcript;
  if (useChanged(transcript?.id ?? null) && transcript !== null) {
    setQuestion((typed) =>
      typed.trim() ? `${typed.trimEnd()} ${transcript.text}` : transcript.text,
    );
  }

  // Built hidden, then shown on the shortcut: the question field is where the
  // hands go, on the first showing and every one after it.
  useEffect(() => {
    if (active && document.activeElement?.getAttribute("role") !== "tab") input.current?.focus();
  }, [active]);

  const [context, setContext] = useState<ActiveContext | null>(null);
  const [include, setInclude] = useState({ selection: false, clipboard: false, files: false });
  const [attaching, setAttaching] = useState(false);
  const [attachFailed, setAttachFailed] = useState(false);
  const toggle = (what: keyof typeof include) =>
    setInclude((current) => ({ ...current, [what]: !current[what] }));

  // The panel was summoned: the question field is where the hands go, and
  // what was in front a moment ago is offered beside it.
  useShellEvent(SHELL_EVENTS.quickAskFocus, () => {
    if (active) input.current?.focus();
  });
  useShellEvent(SHELL_EVENTS.quickAsk, (payload) => {
    if (!active) return;
    input.current?.focus();
    input.current?.select();
    setAttachFailed(false);
    try {
      const found = parseActiveContext(payload);
      setContext(found);
      setInclude({
        selection: found.selection !== null,
        clipboard: false,
        files: found.files.length > 0,
      });
    } catch (error) {
      setContext(null);
      reportShellFailure("could not read what was in front", error);
    }
  });

  const uploadFiles = async (incoming: File[]) => {
    if (!isAuthenticated || attaching) return;
    const generation = uploadGeneration.current;
    const accepted = incoming.filter((file) => {
      if (file.size <= chatMaxUploadSizeMb * 1024 * 1024) return true;
      toast.error(tInput("fileTooLarge", { file: file.name, max: chatMaxUploadSizeMb }));
      return false;
    });
    const queued = accepted.map((file) => ({
      key: nextUpload.current++,
      name: file.name,
      size: file.size,
    }));
    uploadCount.current += accepted.length;
    setPendingFiles((current) => [...current, ...queued]);
    for (const [index, file] of accepted.entries()) {
      if (generation !== uploadGeneration.current) break;
      try {
        // Read the way the agent that answers reads (Codex on #3991).
        const result = await uploadFile(file, selectedAgentId);
        if (generation === uploadGeneration.current) setFiles((current) => [...current, result]);
      } catch (error) {
        if (generation === uploadGeneration.current)
          toast.error(`${file.name}: ${getErrorMessage(error, tErrors, tInput("uploadFailed"))}`);
      } finally {
        if (generation === uploadGeneration.current) {
          uploadCount.current -= 1;
          setPendingFiles((current) => current.filter((item) => item.key !== queued[index]?.key));
        }
      }
    }
  };
  const { isDragging } = useFileDrop({
    onFiles: (incoming) => {
      void uploadFiles(incoming);
    },
    disabled: !active || !isAuthenticated || attaching,
  });
  const chooseFiles = async () => {
    try {
      await setQuickAskPickerOpen(true);
      fileInput.current?.click();
    } catch (error) {
      reportShellFailure("opening Quick Ask file picker", error);
      toast.error(tInput("uploadFailed"));
    }
  };
  const finishPicking = useCallback(() => {
    run("closing Quick Ask file picker", () => setQuickAskPickerOpen(false));
    input.current?.focus();
  }, []);
  useEffect(() => {
    const node = fileInput.current;
    node?.addEventListener("cancel", finishPicking);
    return () => node?.removeEventListener("cancel", finishPicking);
  }, [finishPicking]);
  const togglePin = async () => {
    setPinBusy(true);
    try {
      const current = await quickAskPinned();
      await setQuickAskPinned(!current);
      setPinned(!current);
    } catch (error) {
      reportShellFailure("pinning Quick Ask", error);
      toast.error(t("pinFailed"));
    } finally {
      setPinBusy(false);
    }
  };

  const source = context?.app
    ? context.window
      ? `${context.app} - ${context.window}`
      : context.app
    : t("context.anApp");

  const ask = async (text: string) => {
    if (
      signedOut ||
      !selectedAgentId ||
      isProcessing ||
      voiceActive ||
      attaching ||
      uploadCount.current > 0 ||
      phase === "requesting" ||
      phase === "recording" ||
      phase === "transcribing"
    )
      return;
    const generation = uploadGeneration.current;
    const passages: ContextPassage[] = [];
    if (context?.selection && include.selection) {
      passages.push({ heading: t("context.selectedIn", { source }), text: context.selection });
    }
    if (context?.clipboard && include.clipboard) {
      passages.push({ heading: t("context.fromClipboard"), text: context.clipboard });
    }
    let attached: FileUploadResponse[] = [...files];
    if (context && include.files && context.files.length > 0) {
      setAttaching(true);
      try {
        attached = [
          ...attached,
          ...(await Promise.all(
            (await takeContextFiles()).map((file) => uploadFile(file, selectedAgentId)),
          )),
        ];
      } catch (error) {
        // Asked without the files it was meant to carry is a different question.
        setAttachFailed(true);
        reportShellFailure("could not attach the selected files", error);
        return;
      } finally {
        setAttaching(false);
      }
    }
    if (generation !== uploadGeneration.current) return;
    const content = withContext(text || tInput("analyzeFiles"), passages);
    const named = stillMentioned(text, picked);
    scrolledUp.current = false;
    if (named.length)
      sendMessage(
        content,
        attached.length ? attached.map((file) => file.id) : undefined,
        attached.length ? attached : undefined,
        named,
      );
    else if (attached.length)
      sendMessage(
        content,
        attached.map((file) => file.id),
        attached,
      );
    else sendMessage(content);
    setQuestion("");
    setFiles([]);
    setPicked([]);
    setMentionQuery(null);
    setContext(null);
  };

  // The window is as tall as the panel, so the answer never scrolls a window
  // that has room to grow; the shell keeps it between the question row and a ceiling.
  useEffect(() => {
    const node = panel.current;
    /* v8 ignore next -- the panel renders unconditionally, so it is mounted by the time this runs */
    if (!node || !active) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry)
        run("could not size quick ask", () => resizeQuickAsk(Math.ceil(entry.contentRect.height)));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [active]);

  const openConversation = () => {
    if (!conversationId) return;
    run("could not open the conversation", () => openInConsole(`/chat?id=${conversationId}`));
    run("could not put quick ask away", hideQuickAsk);
  };

  const resetConversation = useConversationStore((s) => s.reset);
  const startOver = () => {
    if (
      attaching ||
      uploadCount.current > 0 ||
      phase === "requesting" ||
      phase === "recording" ||
      phase === "transcribing"
    )
      return;
    if (isProcessing && !conversationId) return;
    uploadGeneration.current += 1;
    setFiles([]);
    clearQueued();
    resetConversation();
    setContext(null);
    setAttachFailed(false);
    setNoDictation(false);
    stopDictation();
    setPicked([]);
    setMentionQuery(null);
    clearMessages();
    scrolledUp.current = false;
    setConversationId(null);
    setAccessRefused(false);
    setQuestion("");
    input.current?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (mentionOpen) {
      if (event.key === "Escape") {
        event.preventDefault();
        setMentionQuery(null);
        return;
      }
      if (matches.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        setMentionIndex(
          (index) =>
            (index + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length,
        );
        return;
      }
      if (matches.length && (event.key === "Enter" || event.key === "Tab")) {
        event.preventDefault();
        const item = matches[mentionIndex];
        if (item && mentionQuery) pickMention(item, mentionQuery);
        return;
      }
    }

    const command = event.metaKey || event.ctrlKey;
    if (event.key === "Escape") {
      event.preventDefault();
      run("could not put quick ask away", hideQuickAsk);
    } else if (event.key === "Enter" && command) {
      event.preventDefault();
      openConversation();
    } else if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      const text = question.trim();
      if (
        (!text && !files.length) ||
        isProcessing ||
        voiceActive ||
        attaching ||
        uploadCount.current > 0
      )
        return;
      void ask(text);
    } else if (event.key.toLowerCase() === "n" && command) {
      event.preventDefault();
      if (!newDisabled) (onNewConversation ?? startOver)();
    }
  };

  const listening = phase === "requesting" || phase === "recording";

  return (
    <div ref={panel} className="quick-ask-panel relative flex max-h-[560px] flex-col">
      {isDragging && (
        <div className="border-ring bg-popover/95 pointer-events-none absolute inset-1 z-50 flex items-center justify-center gap-2 rounded-xl border-2 border-dashed text-sm">
          <Paperclip className="size-5" aria-hidden />
          {tInput("dropFilesAttach")}
        </div>
      )}
      <input
        ref={fileInput}
        type="file"
        multiple
        className="hidden"
        aria-label={tInput("attachFile")}
        onChange={(event) => {
          const incoming = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          finishPicking();
          void uploadFiles(incoming);
        }}
      />
      <header
        className="flex shrink-0 items-center gap-0.5 px-2.5 pt-2.5 pb-1"
        data-tauri-drag-region="deep"
      >
        {tabs ?? (
          <span className="text-muted-foreground px-1.5 text-sm font-medium">{t("title")}</span>
        )}
        <div className="flex-1" />
        {historyButton}
        {!signedOut && (
          <button
            type="button"
            onClick={onNewConversation ?? startOver}
            disabled={
              newDisabled ||
              attaching ||
              pendingFiles.length > 0 ||
              listening ||
              phase === "transcribing" ||
              (isProcessing && !conversationId)
            }
            // i18n-exempt: WAI-ARIA machine-readable key combinations
            aria-keyshortcuts="Meta+N Control+N"
            aria-label={t("newConversation")}
            title={t("newConversationHint")}
            className={HEADER_BUTTON}
          >
            <Plus aria-hidden />
          </button>
        )}
        {asked && !signedOut && (
          <button
            type="button"
            disabled={!conversationId}
            onClick={openConversation}
            aria-label={t("continueInConsole")}
            title={t("continueInConsole")}
            className={HEADER_BUTTON}
          >
            <ArrowUpRight aria-hidden />
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            void togglePin();
          }}
          disabled={pinBusy}
          aria-label={pinned ? t("unpin") : t("pin")}
          aria-pressed={pinned}
          title={pinned ? t("unpin") : t("pin")}
          className={cn(HEADER_BUTTON, pinned && "text-foreground bg-foreground/8")}
        >
          {pinned ? <PinOff aria-hidden /> : <Pin aria-hidden />}
        </button>
        <button
          type="button"
          onClick={() => run("could not put quick ask away", hideQuickAsk)}
          aria-label={t("dismiss")}
          title={t("dismissHint")}
          className={HEADER_BUTTON}
        >
          <X aria-hidden />
        </button>
      </header>
      {historyPanel}
      {!signedOut && !historyPanel && !started && !context && (
        <QuickAskGreeting agentId={selectedAgentId} />
      )}
      <div
        ref={scroller}
        hidden={!started || signedOut}
        role="region"
        aria-label={t("conversation")}
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-1 pb-3 text-sm"
      >
        {historyControl}
        <LiveBrowsesProvider value={{ browses }}>
          <ConversationVisualsProvider
            messages={messages}
            conversationId={conversationId}
            onReport={reportVisual}
            onCompose={setQuestion}
            onSend={(text) => {
              if (!isProcessing) void ask(text);
            }}
          >
            <MessageList messages={messages} />
          </ConversationVisualsProvider>
        </LiveBrowsesProvider>
        {isProcessing &&
          !messages.some((message) => message.role === "assistant" && message.isStreaming) && (
            <p role="status" className="text-muted-foreground flex items-center gap-2 px-1 py-2">
              <Spinner className="size-3.5" aria-hidden />
              {t("thinking")}
            </p>
          )}
        {queuedMessages?.length > 0 && (
          <PendingMessages
            messages={queuedMessages}
            onCancel={cancelQueued}
            onRetry={retryQueued}
            waitingForNetwork={!isConnected}
          />
        )}
        {active && pendingApproval && (
          <ToolApprovalDialog
            savedDecisions={pendingApproval.savedDecisions}
            actionRequests={pendingApproval.actionRequests}
            reviewConfigs={pendingApproval.reviewConfigs}
            onDecisions={sendResumeDecisions}
            disabled={!isConnected || isStopping}
          />
        )}
        {active && pendingQuestions && pendingQuestions.length > 0 && (
          <QuestionPrompt
            questions={pendingQuestions}
            onComplete={sendAskUserResponses}
            disabled={!isConnected || isStopping}
          />
        )}
        {active && pendingConnection && (
          <ConnectAccountPrompt
            request={pendingConnection}
            onRespond={sendConnectionResponse}
            disabled={!isConnected || isStopping}
          />
        )}
      </div>

      {!signedOut && (
        <QuickAskVoice
          agentId={selectedAgentId}
          conversationId={conversationId}
          active={active}
          buttonSlot={callSlot}
          disabled={
            isProcessing ||
            attaching ||
            pendingFiles.length > 0 ||
            listening ||
            phase === "transcribing"
          }
          onConversation={setConversationId}
          onActiveChange={setVoiceActive}
        />
      )}
      <div className="panel composer-box focus-within:border-foreground/20 mx-3 mb-3 shrink-0 rounded-2xl transition-colors">
        {(files.length > 0 || pendingFiles.length > 0) && (
          <div className="flex gap-2 overflow-x-auto px-3 pt-3">
            {files.map((file) => (
              <AttachmentCard
                key={file.id}
                file={file}
                onRemove={() =>
                  setFiles((current) => current.filter((item) => item.id !== file.id))
                }
              />
            ))}
            {pendingFiles.map((file) => (
              <PendingAttachmentCard key={file.key} name={file.name} size={file.size} />
            ))}
          </div>
        )}
        <textarea
          ref={input}
          rows={1}
          value={question}
          disabled={signedOut}
          onChange={(event) => {
            setQuestion(event.target.value);
            setMentionQuery(mentionAt(event.target.value, event.target.selectionStart));
            setNoDictation(false);
          }}
          onClick={(event) =>
            setMentionQuery(
              mentionAt(event.currentTarget.value, event.currentTarget.selectionStart),
            )
          }
          aria-autocomplete="list"
          aria-controls={mentionOpen ? mentionMenuId : undefined}
          aria-activedescendant={
            mentionOpen && matches.length ? `${mentionMenuId}-${mentionIndex}` : undefined
          }
          onPaste={(event) => {
            const incoming = Array.from(event.clipboardData.files);
            if (!incoming.length || !isAuthenticated) return;
            event.preventDefault();
            void uploadFiles(incoming);
          }}
          onKeyDown={onKeyDown}
          placeholder={signedOut ? t("signedOut") : t("placeholder")}
          aria-label={t("placeholder")}
          className="text-foreground placeholder:text-muted-foreground block field-sizing-content max-h-32 min-h-12 w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-base leading-6 outline-none"
        />
        <div className="flex items-center gap-1 px-2 pb-2">
          <button
            type="button"
            onClick={() => {
              void chooseFiles();
            }}
            disabled={!isAuthenticated || attaching}
            aria-label={tInput("attachFile")}
            title={tInput("attachFileHint")}
            className={COMPOSER_BUTTON}
          >
            <Paperclip aria-hidden />
          </button>
          {!signedOut && active && <AgentPicker />}
          <div className="ml-auto flex shrink-0 items-center gap-1">
            <span ref={setCallSlot} className="contents" />
            <button
              type="button"
              aria-label={listening ? t("stopDictation") : t("startDictation")}
              title={listening ? t("stopDictation") : t("startDictation")}
              aria-pressed={listening}
              disabled={signedOut || voiceActive || phase === "transcribing" || isProcessing}
              onClick={() => {
                if (listening) {
                  held.current = false;
                  stopDictation();
                } else if (dictation.engine === "server") {
                  held.current = true;
                  setNoDictation(false);
                  void dictation.actions.start();
                } else setNoDictation(true);
              }}
              className={COMPOSER_BUTTON}
            >
              <Mic className={cn(listening && "text-destructive")} aria-hidden />
            </button>
            {listening ? (
              <Mic
                className="text-destructive size-4 shrink-0 motion-safe:animate-pulse"
                aria-label={t("listening")}
              />
            ) : null}
            {isProcessing ? (
              <button
                type="button"
                onClick={stopGeneration}
                disabled={isStopping}
                aria-label={
                  isStopping
                    ? tInput("stopping")
                    : isFollowingOtherTurn
                      ? tInput("stopFollowing")
                      : tInput("stopGenerating")
                }
                className={PRIMARY_BUTTON}
              >
                {isStopping ? (
                  <Spinner className="size-4" aria-hidden />
                ) : (
                  <span className="size-3 rounded-[3px] bg-current" aria-hidden />
                )}
              </button>
            ) : (
              <button
                type="button"
                aria-label={tInput("send")}
                disabled={
                  signedOut ||
                  voiceActive ||
                  !selectedAgentId ||
                  (!question.trim() && !files.length) ||
                  pendingFiles.length > 0 ||
                  attaching ||
                  listening ||
                  phase === "transcribing"
                }
                onClick={() => {
                  const text = question.trim();
                  if ((text || files.length) && !attaching) void ask(text);
                }}
                className={PRIMARY_BUTTON}
              >
                <ArrowUp className="size-4.5 stroke-[2.5]" aria-hidden />
              </button>
            )}
          </div>
        </div>
      </div>
      {!signedOut &&
        (!selectedAgentId || dictation.state.reason === "mic_denied" || noDictation) && (
          <button
            type="button"
            className="text-muted-foreground px-5 pb-3 text-left text-xs hover:underline"
            onClick={() =>
              run("opening feature setup", () =>
                openInConsole(
                  `/desktop/readiness?repair=${dictation.state.reason === "mic_denied" ? "microphone" : "agent"}`,
                ),
              )
            }
          >
            {t("repairSetup")}
          </button>
        )}
      {mentionOpen && mentionQuery && (
        <div className="mx-3 mb-3">
          <MentionPalette
            id={mentionMenuId}
            placement="inline"
            items={matches}
            more={offer.more}
            selectedIndex={mentionIndex}
            onSelectIndex={setMentionIndex}
            onPick={(item) => pickMention(item, mentionQuery)}
            isLoading={offered.isLoading}
            failed={offered.isError}
            full={mentions.length >= MAX_MENTIONS ? MAX_MENTIONS : undefined}
          />
        </div>
      )}
      {context && !signedOut ? (
        <ContextChips
          context={context}
          include={include}
          onToggle={toggle}
          onAllow={() => run("could not open the privacy settings", openAccessibilitySettings)}
        />
      ) : null}
      {attaching || attachFailed ? (
        <p role="status" className="text-muted-foreground px-5 pb-3 text-xs">
          {attaching ? t("context.attaching") : t("context.attachFailed")}
        </p>
      ) : null}
      {listening || phase === "transcribing" || noDictation ? (
        <p role="status" className="text-muted-foreground px-5 pb-3 text-xs">
          {noDictation ? t("noDictation") : listening ? t("listening") : t("transcribing")}
        </p>
      ) : null}
      {accessRefused ? (
        <p role="status" className="text-muted-foreground px-5 pb-3 text-xs">
          {t("computerAccessInConsole")}
        </p>
      ) : null}
      {signedOut ? (
        <div className="px-5 pb-4">
          <button
            type="button"
            onClick={() => run("could not bring the console forward", showConsole)}
            className="text-brand text-sm hover:underline"
          >
            {t("openConsole")}
          </button>
        </div>
      ) : null}

      {!signedOut && (!isConnected || !started) && (
        <p className="text-muted-foreground shrink-0 px-5 pb-3 text-xs">
          {isConnected ? t("hint") : t("offline")}
        </p>
      )}
      {active && (
        <>
          <FilePreviewDialog />
          <SourcesPanel contained />
          <BrowserPanel browses={browses} />
        </>
      )}
    </div>
  );
}

const CHIP =
  "flex max-w-full items-center gap-2 rounded-full border px-3 py-1 text-xs transition-colors";

/** One chip per thing found in front: on, it goes with the question; off, it does not. */
function ContextChips({
  context,
  include,
  onToggle,
  onAllow,
}: {
  context: ActiveContext;
  include: { selection: boolean; clipboard: boolean; files: boolean };
  onToggle: (what: "selection" | "clipboard" | "files") => void;
  onAllow: () => void;
}) {
  const t = useTranslations("desktop.quickAsk.context");
  const chip = (on: boolean) =>
    cn(
      CHIP,
      on
        ? "bg-muted text-foreground border-transparent"
        : "text-muted-foreground border-dashed hover:text-foreground",
    );
  return (
    <div className="flex flex-wrap gap-2 px-3 pb-3">
      {context.selection ? (
        <button
          type="button"
          aria-pressed={include.selection}
          onClick={() => onToggle("selection")}
          title={context.selection}
          className={chip(include.selection)}
        >
          <Quote className="size-3 shrink-0" aria-hidden />
          <span className="truncate">{t("selection", { app: context.app ?? t("anApp") })}</span>
        </button>
      ) : null}
      {context.files.length > 0 ? (
        <button
          type="button"
          aria-pressed={include.files}
          onClick={() => onToggle("files")}
          title={context.files.join("\n")}
          className={chip(include.files)}
        >
          <Files className="size-3 shrink-0" aria-hidden />
          <span className="truncate">{t("files", { count: context.files.length })}</span>
        </button>
      ) : null}
      {context.clipboard ? (
        <button
          type="button"
          aria-pressed={include.clipboard}
          onClick={() => onToggle("clipboard")}
          title={context.clipboard}
          className={chip(include.clipboard)}
        >
          <Clipboard className="size-3 shrink-0" aria-hidden />
          <span className="truncate">{t("clipboard")}</span>
        </button>
      ) : null}
      {!context.accessibility && context.app ? (
        <button type="button" onClick={onAllow} className={chip(false)}>
          <ShieldCheck className="size-3 shrink-0" aria-hidden />
          <span className="truncate">{t("allow")}</span>
        </button>
      ) : null}
    </div>
  );
}
