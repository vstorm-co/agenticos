"use client";

import {
  useState,
  useRef,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useCallback,
  useMemo,
} from "react";
import type { ReactNode, RefObject } from "react";
import { isRenderSafeImage } from "@/lib/file-kinds";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { Button, Spinner } from "@/components/ui";
import { ArrowUp, Check, Mic, MicOff, Plug } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { ReactionPicker } from "./reaction-strip";
import { uploadFile, type FileUploadResponse } from "@/lib/file-api";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { createPortal } from "react-dom";

import { AttachmentCard, PendingAttachmentCard } from "./attachment-card";
import { AttachmentRow } from "./attachment-row";
import { ReplyingTo } from "./reply-quote";
import { browserSpeechFailure } from "./browser-speech-failure";
import { DIRECT_UPLOAD_BYTES, uploadWorkspaceFile } from "@/lib/workspace-upload";
import { useChatStore, useOrgStore } from "@/stores";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import { useMainChat, useMinimalComposer } from "./main-chat-context";
import "./composer-action.css";
import { RunRing } from "@/components/ui/run-ring";
import { useAnswerTick } from "@/hooks/use-answer-tick";
import { launchMessage } from "@/lib/send-motion";
import {
  ComposerSheet,
  type AttachSource,
  type ComposerCall,
  type ComposerProject,
} from "./composer-sheet";

/** Keep upload state here while the owning surface places its attachment tray. */
function into(slot: HTMLElement | null | undefined, row: React.ReactNode): React.ReactNode {
  return slot == null ? row : createPortal(row, slot);
}
import {
  BUILTIN_COMMANDS,
  resolveBuiltin,
  searchCommands,
  type SlashCommand,
  type SlashCommandContext,
} from "./slash-commands";
import { SlashCommandPalette } from "./slash-command-palette";
import { ComposerEditor, type ComposerEditorHandle } from "./composer-editor";
import { LocalAgentChip } from "./local-agent-chip";
import { useComposerTools } from "@/components/rooms/composer-tools";
import { withEmoji, type Draft } from "@/lib/emoticons";
import { RoomLinks } from "./room-link-preview";
import { MentionPalette } from "./mention-palette";
import { MentionPanel } from "./mention-panel";
import { ConnectionsToAdd } from "./connections-to-add";
import { ConnectOwnServerDialog } from "@/components/agents/connect-server-dialog";
import type { McpCatalogEntry } from "@/types/mcp";
import { AiConsentGate } from "./ai-consent-gate";
import { KnowledgeIcon, SkillIcon } from "@/components/icons/product-icons";
import { useMentionables } from "@/hooks/use-mentionables";
import {
  MAX_MENTIONS,
  insertMention,
  mentionAt,
  shortlisted,
  stillMentioned,
  type MentionQuery,
} from "@/lib/mentions";
import type { MessageReply } from "@/types";
import type { Mentionable } from "@/types/mention";
import { FileDropOverlay } from "@/components/files";
import { useChanged } from "@/hooks/use-changed";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell, reportShellFailure } from "@/lib/desktop/shell";
import { openAttachSheet } from "@/lib/mobile/attach";
import { haptic } from "@/lib/mobile/haptics";
import type { SharedContent } from "@/lib/mobile/shared";
import { useFileDrop } from "@/hooks/use-file-drop";
import { useTranslations } from "next-intl";
import type { UseMicrophoneResult } from "voice-glow";
import { wordCount, type DictationActions, type DictationState } from "@/hooks/use-dictation";
import type { ComposerDictation as DictationEngine } from "@/lib/dictation-api";

import { movesOn } from "./dictation-strip";

/**
 * Dictation for the selected agent, as the composer needs it.
 *
 * The recording itself lives in the page (`useDictation` beside the microphone),
 * because the glow around the box reads its phase; this component only shows
 * it, and inserts what comes back.
 */
export interface ComposerDictation {
  /**
   * `server` when the selected agent's Dictation switch sends recordings to a
   * provider it can reach; `browser`, the browser's own recognition, otherwise.
   */
  engine: DictationEngine | "ios";
  state: DictationState;
  actions: DictationActions;
}

/**
 * Past this many characters, a paste is a file rather than a message.
 *
 * The whole design decision is this number. Somebody who pastes a paragraph and
 * presses enter meant that to *be* the message, so the threshold has to sit
 * above anything a person would type-or-paste as a question — 2000 characters is
 * roughly 350 words, longer than any question and shorter than any document.
 * Below it nothing changes: the text lands in the textarea as it always has.
 */
const PASTE_AS_FILE_CHARS = 2000;

/** A file queued for upload, shown as a card before the server has answered. */
interface PendingUpload {
  percent?: number;
  key: number;
  name: string;
  size: number;
  imageUrl?: string;
}

/**
 * An attached file and whether it arrived as a paste.
 *
 * The flag travels with the file rather than in a second set keyed by id. It is
 * knowledge only this component has — the server is handed a `text/plain` file
 * and cannot tell one from any other — so a parallel structure would be a
 * parallel structure that can drift, for no gain.
 */
interface Attachment {
  file: FileUploadResponse;
  pasted: boolean;
}

/** Code, logs and other plain text the server reads as text (#3986). */
const TEXT_SUFFIXES =
  ".adoc,.bash,.bat,.bib,.c,.cc,.cfg,.cjs,.conf,.cpp,.cs,.cxx,.dart,.diff,.fish,.go,.gql,.gradle,.graphql,.h,.hcl,.hh,.hpp,.ini,.java,.jsonl,.jsx,.kt,.kts,.lock,.log,.lua,.m,.markdown,.mjs,.mm,.ndjson,.patch,.php,.pl,.properties,.proto,.ps1,.r,.rb,.rs,.rst,.scala,.srt,.svelte,.swift,.tex,.tf,.tsv,.vtt,.vue,.zsh";

/**
 * What the file picker offers: the types an attachment may be.
 *
 * Archives included (#2479): an agent with a workspace unpacks one into it, and one
 * without says it cannot - the composer does not know which agent will answer.
 */
const ACCEPTED =
  "image/jpeg,image/png,image/gif,image/webp,image/tiff,.tiff,.tif,.txt,.md,.csv,.json,.py,.js,.ts,.tsx,.html,.css,.yaml,.yml,.toml,.xml,.sql,.sh,.pdf,.docx,.doc,.xlsx,.xlsm,.xls,.pptx,.odt,.ods,.odp,.msg,application/msword,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.presentationml.presentation,application/vnd.ms-outlook,application/vnd.oasis.opendocument.text,application/vnd.oasis.opendocument.spreadsheet,application/vnd.oasis.opendocument.presentation,application/xml,.zip,.tar.gz,.tgz,application/zip,application/x-zip-compressed,application/gzip,application/x-gzip," +
  TEXT_SUFFIXES;

export interface ComposerDraft {
  text: string;
  consume: () => void;
}

/** Text and explicit picks are restored together, so a draft cannot change its recipient. */
export interface ThreadDraft {
  attachments?: Attachment[];
  text: string;
  picked: Mentionable[];
}

export type StopBrowserDictation = (mode?: "abort") => void;

interface ChatInputProps {
  /** The reply a room's thread is answering; elsewhere the chat keeps its own. */
  answering?: { to: MessageReply | null; cancel: () => void };
  containerProjectId?: string | null;
  containerConversationId?: string | null;
  composerDraft?: ComposerDraft;
  /** Focus once the composer becomes writable on entry to the main chat. */
  autoFocus?: boolean;
  /** Re-arm entry focus for an explicit New chat without remounting the editor. */
  focusRequest?: number;
  /** `@` offers only people and agents, as a room does. */
  roomMentions?: boolean;
  /**
   * The agent whose skills, connections and knowledge a room's `+` offers while
   * the message names none; `answers` where it is asked unnamed, in its own thread.
   */
  roomAgent?: { id: string; answers: boolean };
  roomId?: string;
  dropArea?: RefObject<HTMLElement | null>;
  /** The room's own composer, which can also ask a poll and send later; a thread's cannot. */
  roomTools?: boolean;
  /** A phone can post to people before it may send a question to an agent. */
  roomConsentRequired?: (mentions: Mentionable[]) => boolean;
  /** A draft can be written while the picker has no runnable recipient. */
  missingRecipient?: boolean;
  undoScope?: string;
  onSend: (
    message: string,
    fileIds?: string[],
    files?: FileUploadResponse[],
    mentions?: Mentionable[],
  ) => void;
  /**
   * The agent this turn is addressed to, whose servers, delegates and knowledge
   * `@` offers (#2189). Absent where the composer offers no mentions.
   */
  agentId?: string | null;
  /** Offer what the Builder's draft reaches - its test panel runs the draft. */
  mentionsFromDraft?: boolean;
  /** Who answers, named in the empty box: "Message AgenticOS". */
  agentName?: string;
  /** What the empty box says instead of naming who answers: "Reply in the thread". */
  placeholder?: string;
  disabled?: boolean;
  isProcessing?: boolean;
  /** A live or parked run can be stopped even while the composer is disabled. */
  canStop?: boolean;
  /** The latest turn ended with an answer, not stopped or failed: a tick stands where Stop was. */
  answered?: boolean;
  stopDisabled?: boolean;
  isFollowingOtherTurn?: boolean;
  /** When set, a stop control replaces the send button for a stoppable run. */
  onStop?: () => void;
  /** Local actions for slash commands. Wire from <ChatContainer>. */
  slashContext?: SlashCommandContext;
  /** Effective slash commands (built-ins + user customs, after overrides). */
  commands?: SlashCommand[];
  /**
   * Where to draw what is attached, when the page wants it somewhere else.
   *
   * The row belongs above the composer's own box, which this component is inside
   * rather than around - see `into`. Absent, it renders in place.
   */
  attachmentSlot?: HTMLElement | null;
  /**
   * The microphone the voice glow listens to, opened by this component's own
   * button and owned by the caller - the glow is drawn around the composer box,
   * which this component is inside rather than around. Optional, because a
   * caller that draws no glow has nothing to listen with and dictation does not
   * need it: the Web Speech API captures its own audio.
   */
  mic?: UseMicrophoneResult;
  /**
   * Who answers - drawn on the control row after the attach button.
   *
   * Slots rather than a row of the caller's own, because the send button has to
   * stay inside this `<form>` to submit it.
   */
  controlsSlot?: ReactNode;
  /** Opens the project picker from the `+`; absent where a chat cannot change project. */
  onProject?: () => void;
  /** The same choice as a list beside the `+` menu, where there is room for one. */
  projectPanel?: (close: () => void) => ReactNode;
  /** The project the chat is in, or will start in, which the `+` names. */
  project?: ComposerProject | null;
  /**
   * Icons drawn before the microphone: what the conversation is using, and the
   * model it runs on. Icons, because a line of readings and a model's name took
   * the width of the row and were read past on every message.
   */
  actionsSlot?: ReactNode;
  /**
   * The same controls as rows of the phone's `+` sheet, where the composer's one
   * row has no room for them (#2066). The caller hides `actionsSlot` there.
   */
  phoneRows?: ReactNode;
  /** The voice call, as a row of the `+` menu. */
  call?: ComposerCall;
  /** Drawn round the primary button: how full the conversation's context is. */
  primaryRing?: ReactNode;
  /**
   * Drawn in Send's place while there is nothing to send - the call button, so
   * an empty box offers a call and a written one sends it (#2301).
   */
  idleSlot?: ReactNode;
  /**
   * The socket is down: the box says it is reconnecting where it would ask for a
   * message - the one place a person looks when they cannot send (#2301).
   */
  offline?: boolean;
  /**
   * The selected agent's dictation engine and any recording in progress.
   * Absent, the microphone is the browser's own speech recognition.
   */
  dictation?: ComposerDictation;
  /**
   * Start dictating as if the microphone were pressed - a phone shortcut's
   * "Dictate" (#2097), set once the agent's engine is known. `onDictateStarted`
   * hears that it was taken, so it is taken once.
   */
  dictateNow?: boolean;
  onDictateStarted?: () => void;
  /**
   * Hears when the browser's own recognition starts listening, with how to stop
   * it, and when it stops - for the page's dictation pill (#54).
   */
  onListeningChange?: (stop: StopBrowserDictation | null) => void;
  /**
   * Files handed in from outside the composer - the AI Architect's screenshot of
   * the page (#2063) - attached as if picked, once per `id`.
   */
  incoming?: IncomingFiles | null;
  /** Called as the person types, so a shared chat can say they are. */
  onTyping?: () => void;
  /** Whether the box holds words of the person's own, as it changes. */
  onDraftChange?: (drafting: boolean) => void;
  onMentionOpenChange?: (open: boolean) => void;
  threadDraft?: ThreadDraft;
  onThreadClose?: (draft: ThreadDraft) => void;
  /**
   * Projects `@` offers beside what the agent reaches, before the first message;
   * picking one starts the chat in it rather than mentioning it.
   */
  projects?: Mentionable[];
  onPickProject?: (projectId: string) => void;
  /**
   * Teammates `@` offers too (#3746): a message naming one is a note for them,
   * which they are told about, and the agent is not.
   */
  people?: Mentionable[];
  loadingPeople?: boolean;
  /**
   * Other agents `@` can bring into the chat: the first one named answers the
   * message instead of the picked agent, and the others after it.
   */
  participants?: Mentionable[];
  /**
   * Asked before a message naming people goes out. Answers the mentions to send,
   * with the shares the author chose for whoever cannot open the chat, or null to
   * keep the message in the box unsent.
   */
  confirmMentions?: (mentions: Mentionable[]) => Promise<Mentionable[] | null>;
  /**
   * For an explicitly text-only composer there is nothing to attach,
   * a pasted or handed-in file is not taken, and a long paste stays text.
   */
  textOnly?: boolean;
}

/** Files to attach from outside the composer, once per `id`, and words to go with them. */
export interface IncomingFiles {
  id: number;
  files: File[];
  /** Written into the message, after whatever is already being typed. */
  text?: string;
}

/** What a composer has taken: another chat opens another composer, which must not again. */
const TAKEN = new WeakSet<IncomingFiles>();

/** The kinds the `+` menu lists on their own, under the names the sidebar has for them. */
const OFFERED_KINDS = [
  { kind: "skill", label: "skills", icon: SkillIcon },
  { kind: "mcp", label: "connections", icon: Plug },
  { kind: "collection", label: "knowledge", icon: KnowledgeIcon },
] as const;

const PRIMARY_ACTION_FACE =
  "chat-input-primary-face bg-action text-action-foreground border-foreground/10 group-hover:bg-action-hover group-active:bg-action-active flex size-9 items-center justify-center rounded-lg border";

/** Whether typing happens on a touch keyboard - a phone or a tablet. */
function touchKeyboard(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches === true;
}

/** What belongs to an agent, and means nothing said to a room at large. */
const AGENT_KINDS: ReadonlySet<Mentionable["kind"]> = new Set(["skill", "mcp", "collection"]);

function mentionKeyOf(item: Mentionable): string {
  return `${item.kind}:${item.id}`;
}

export function ChatInput({
  containerProjectId,
  containerConversationId,
  autoFocus = false,
  focusRequest = 0,
  roomMentions = false,
  roomAgent,
  roomId,
  dropArea,
  roomTools = false,
  roomConsentRequired,
  missingRecipient = false,
  undoScope,
  onSend,
  disabled,
  isProcessing,
  canStop = isProcessing,
  answered = false,
  stopDisabled = false,
  isFollowingOtherTurn = false,
  onStop,
  slashContext,
  commands,
  attachmentSlot,
  mic,
  controlsSlot,
  onProject,
  projectPanel,
  project,
  actionsSlot,
  phoneRows,
  call,
  primaryRing,
  idleSlot,
  offline = false,
  dictation,
  dictateNow = false,
  onDictateStarted,
  onListeningChange,
  incoming = null,
  textOnly = false,
  agentId = null,
  mentionsFromDraft = false,
  agentName,
  placeholder,
  onTyping,
  onDraftChange,
  onMentionOpenChange,
  threadDraft,
  onThreadClose,
  composerDraft,
  projects,
  people,
  loadingPeople,
  participants,
  confirmMentions,
  onPickProject,
  answering,
}: ChatInputProps) {
  const mainChat = useMainChat();
  const minimal = useMinimalComposer();
  const tErrors = useTranslations("errors");
  const t = useTranslations("chat.input");
  const nav = useTranslations("nav");
  const consent = useTranslations("chat.aiConsent");
  // The message this turn will answer, chosen with Reply on it.
  const chatReply = useChatStore((state) => state.replyTo);
  const setReplyTo = useChatStore((state) => state.setReplyTo);
  const replyTo = answering ? answering.to : chatReply;
  const cancelReply = answering?.cancel ?? (() => setReplyTo(null));
  const tCommands = useTranslations("chat.commands");
  const tDictation = useTranslations("chat.dictation");
  const { chatMaxUploadSizeMb } = usePublicConfig();
  const [message, setMessage] = useState(threadDraft?.text ?? "");
  // Clearing through React bypasses contentEditable's undo history. Keep one
  // text snapshot, never references to files already bound to another message.
  const cleared = useRef("");
  useEffect(() => {
    cleared.current = "";
  }, [focusRequest, undoScope]);
  const [lastComposerDraft, setLastComposerDraft] = useState<string>();
  if (composerDraft?.text !== lastComposerDraft) {
    setLastComposerDraft(composerDraft?.text);
    if (composerDraft) setMessage(composerDraft.text);
  }
  useEffect(() => {
    composerDraft?.consume();
  }, [composerDraft]);
  const [confirmingMentions, setConfirmingMentions] = useState(false);
  const pendingMentionSubmission = useRef(false);
  const drafting = message.length > 0;
  useEffect(() => onDraftChange?.(drafting), [drafting, onDraftChange]);
  const [attachedFiles, setAttachedFiles] = useState<Attachment[]>(threadDraft?.attachments ?? []);
  const [pending, setPending] = useState<PendingUpload[]>([]);
  const [isListening, setIsListening] = useState(false);
  const pendingKey = useRef(0);
  const pendingPreviews = useRef(new Map<number, string>());
  useEffect(() => {
    const previews = pendingPreviews.current;
    return () => {
      for (const url of previews.values()) URL.revokeObjectURL(url);
      previews.clear();
    };
  }, []);
  const isUploading = pending.length > 0;
  // A document parser connection reads in the background; the turn would only
  // wait for it on the server, so Send waits here, where the chip says why.
  const isReading = attachedFiles.some(({ file }) => file.read_status === "pending");
  function finishReading(id: string, info: FileUploadResponse) {
    setAttachedFiles((prev) =>
      prev.map((attachment) =>
        attachment.file.id === id && attachment.file.read_status === "pending"
          ? {
              ...attachment,
              file: {
                ...attachment.file,
                read_status: info.read_status,
                read_error: info.read_error ?? null,
                preview: info.preview,
              },
            }
          : attachment,
      ),
    );
  }
  // Slash-command palette state. Open while message starts with "/" and the
  // caller wired a context - without one, commands have nothing to do.
  const [paletteIndex, setPaletteIndex] = useState(0);
  const editorRef = useRef<ComposerEditorHandle>(null);
  const entryFocusRequested = useRef(autoFocus);
  const initialFocusAttempted = useRef(false);
  const interactedWhileConnecting = useRef(false);
  const previousFocusRequest = useRef(focusRequest);
  useLayoutEffect(() => {
    if (previousFocusRequest.current === focusRequest) return;
    previousFocusRequest.current = focusRequest;
    entryFocusRequested.current = autoFocus;
    initialFocusAttempted.current = false;
    interactedWhileConnecting.current = false;
  }, [autoFocus, focusRequest]);
  useEffect(() => {
    if (!entryFocusRequested.current || !disabled || initialFocusAttempted.current) return;
    const noteInteraction = (event: Event) => {
      if (
        event.target instanceof Element &&
        event.target.closest(
          "button, a[href], input, textarea, select, [contenteditable='true'], [role='combobox']",
        )
      )
        interactedWhileConnecting.current = true;
    };
    document.addEventListener("pointerdown", noteInteraction, true);
    document.addEventListener("focusin", noteInteraction, true);
    return () => {
      document.removeEventListener("pointerdown", noteInteraction, true);
      document.removeEventListener("focusin", noteInteraction, true);
    };
  }, [disabled, focusRequest]);
  useEffect(() => {
    if (!entryFocusRequested.current || disabled || initialFocusAttempted.current) return;
    initialFocusAttempted.current = true;
    // A phone must not open its keyboard or switch the composer's layout while
    // the person is reaching for an action after navigation.
    if (touchKeyboard()) return;
    // A navigation button may still be focused on arrival. Only preserve an
    // editable field, a dialog, or a control used after this composer mounted.
    if (
      interactedWhileConnecting.current ||
      document.activeElement?.closest("[role='dialog'], [role='alertdialog'], [role='menu']") ||
      document.activeElement?.matches(
        "input, textarea, select, [contenteditable='true'], [role='combobox']",
      )
    )
      return;
    editorRef.current?.focus({ preventScroll: true });
  }, [disabled, focusRequest]);
  // Reply was just chosen on a message: the person goes on to type the answer.
  useEffect(() => {
    if (replyTo) editorRef.current?.focus({ preventScroll: true });
  }, [replyTo]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const recognitionRef = useRef<SpeechRecognition | null>(null);

  const recorder = dictation && dictation.engine !== "browser" ? dictation : null;
  const phase = recorder?.state.phase ?? "idle";
  // The box is the recording's while it runs and while its text is on the way:
  // nothing typed then would survive the insertion, and nothing may be sent.
  const dictating = phase === "requesting" || phase === "recording" || phase === "transcribing";
  // Where the person was in the text when they pressed the mic, and the text it
  // points into; the transcript lands there, replacing a selection.
  const [caret, setCaret] = useState<{ from: number; to: number; text: string } | null>(null);
  const [placeCaret, setPlaceCaret] = useState<{ at: number; length: number } | null>(null);
  const [announcement, setAnnouncement] = useState("");

  if (useChanged(phase)) {
    if (phase === "recording") setAnnouncement(tDictation("announceRecording"));
    else if (phase === "transcribing") setAnnouncement(tDictation("announceTranscribing"));
  }
  const remaining = phase === "recording" ? (recorder?.state.remaining ?? null) : null;
  if (useChanged(remaining !== null) && remaining !== null) {
    setAnnouncement(tDictation("announceLeft", { count: remaining }));
  }
  // Once per transcript: inserted during render, so the text and the caret
  // never show a frame apart.
  const transcript = recorder?.state.transcript ?? null;
  if (useChanged(transcript?.id ?? null) && transcript !== null && caret !== null) {
    // The box is writable while a failed recording waits for Retry, so the text
    // can change between the press and the transcript. The saved offsets point
    // into text that is gone then, and the transcript goes at the end instead.
    const kept = message === caret.text;
    const from = kept ? caret.from : message.length;
    const to = kept ? caret.to : message.length;
    const before = message.slice(0, from);
    const after = message.slice(to);
    const join = before.length > 0 && !/\s$/.test(before) ? " " : "";
    const gap = after.length > 0 && !/^\s/.test(after) ? " " : "";
    const inserted = join + transcript.text + gap;
    setMessage(before + inserted + after);
    setCaret(null);
    setPlaceCaret({ at: from + inserted.length, length: inserted.length });
    setAnnouncement(tDictation("announceInserted", { count: wordCount(transcript.text) }));
  }

  // After the render that holds the text: focus the box and put the caret
  // after what was inserted, ready to edit it.
  useEffect(() => {
    if (placeCaret === null) return;
    const frame = requestAnimationFrame(() => editorRef.current?.setCaret(placeCaret.at));
    return () => cancelAnimationFrame(frame);
  }, [placeCaret]);

  // Focus went to <body> with the bar, which unmounts when dictation ends without
  // a transcript; back to the box, beside the strip that says what happened.
  const wasDictating = useRef(false);
  useEffect(() => {
    const ended = wasDictating.current && !dictating;
    wasDictating.current = dictating;
    if (ended && document.activeElement === document.body)
      editorRef.current?.focus({ preventScroll: true });
  }, [dictating]);

  const startDictation = () => {
    const end = { from: message.length, to: message.length };
    setCaret({ ...(editorRef.current?.selection() ?? end), text: message });
    void recorder?.actions.start();
  };

  const showPalette = !!slashContext && message.startsWith("/") && !message.includes("\n");
  // `@`-mentions (#2189): what was picked, and the one being typed at the caret.
  // A pick stays in the text as `@Name`; deleting that text unpicks it, so what
  // is sent is always what the message still says.
  const [picked, setPicked] = useState<Mentionable[]>(threadDraft?.picked ?? []);
  // Keying by root keeps undo and selection local. Save the last edit only
  // on close, without redrawing the transcript on every keystroke.
  const keepDraft = useEffectEvent(() =>
    onThreadClose?.({
      text: message,
      picked,
      ...(attachedFiles.length ? { attachments: attachedFiles } : {}),
    }),
  );
  useEffect(
    () => () => {
      keepDraft();
    },
    [],
  );
  const named = useMemo(() => stillMentioned(message, picked), [message, picked]);
  // In a room the agent asked is the one the message names, or the thread's own;
  // until one is, the + offers what the room's last agent has.
  const askedAgentId = roomMentions
    ? (named.find((item) => item.kind === "participant")?.id ??
      (roomAgent?.answers ? roomAgent.id : null))
    : agentId;
  const offeringAgentId = askedAgentId ?? roomAgent?.id ?? null;
  const offered = useMentionables(offeringAgentId, mentionsFromDraft);
  // What an agent has goes with it: taken out of the message, or swapped for
  // another, its skills are words again rather than a request nobody can meet.
  const mentions = useMemo(() => {
    if (!roomMentions) return named;
    const has = new Set(offered.items.map(mentionKeyOf));
    return named.filter(
      (item) =>
        !AGENT_KINDS.has(item.kind) ||
        (askedAgentId !== null && (offered.isLoading || has.has(mentionKeyOf(item)))),
    );
  }, [named, roomMentions, offered.items, offered.isLoading, askedAgentId]);
  const [mentionQuery, setMentionQuery] = useState<MentionQuery | null>(null);
  // The highlight is held as what it is, not where it is: people are ordered by
  // who is reachable, so a presence update can reorder the list under the menu.
  const [mentionKey, setMentionKey] = useState<string | null>(null);
  // `@` in a room addresses somebody: people and runnable agents. What an agent
  // has is picked from the `+`.
  const mentionOpen = mentionQuery !== null && (roomMentions || agentId !== null) && !showPalette;
  useEffect(() => {
    if (!mentionOpen || !onMentionOpenChange) return;
    onMentionOpenChange(true);
    return () => onMentionOpenChange(false);
  }, [mentionOpen, onMentionOpenChange]);
  const mentionOffer = useMemo(() => {
    if (!mentionOpen || !mentionQuery) return { items: [], more: {} };
    // An agent the person can bring in is offered once, as somebody to answer:
    // naming it hands it the message rather than a task.
    const joining = new Set((participants ?? []).map((agent) => agent.id));
    const reachable = roomMentions
      ? []
      : offered.items.filter((item) => item.kind !== "agent" || !joining.has(item.id));
    return shortlisted(
      [...reachable, ...(participants ?? []), ...(people ?? []), ...(projects ?? [])],
      mentionQuery.query,
    );
  }, [mentionOpen, mentionQuery, offered.items, participants, people, projects, roomMentions]);
  const mentionMatches = mentionOffer.items;
  const loadingMentions = offered.isLoading || !!loadingPeople;
  // Enter picks the highlighted suggestion. Don't post a half-typed name while it loads.
  const waitingForMention = mentionOpen && !mentionMatches.length && loadingMentions;
  const mentionIndex = Math.max(
    mentionMatches.findIndex((item) => mentionKeyOf(item) === mentionKey),
    0,
  );
  const setMentionIndex = (index: number) => {
    const item = mentionMatches[index];
    setMentionKey(item ? mentionKeyOf(item) : null);
  };
  if (useChanged(`${mentionMatches.length}|${mentionQuery?.query ?? ""}`)) setMentionKey(null);
  // Another agent's servers and knowledge are not this one's, so a switch drops
  // what was picked for the previous one rather than sending what it cannot reach.
  if (useChanged(agentId ?? "") && picked.length > 0) setPicked([]);

  // Where the caret goes once the picked `@query` is replaced - set as that text
  // commits, so the next keystroke lands after what was picked.
  const caretAfterPick = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caretAfterPick.current === null) return;
    editorRef.current?.setCaret(caretAfterPick.current);
    caretAfterPick.current = null;
  }, [message]);

  const emojiRange = useRef<{ from: number; to: number } | null>(null);
  const insertEmoji = (emoji: string) => {
    const { from, to } = emojiRange.current ?? { from: message.length, to: message.length };
    caretAfterPick.current = from + emoji.length;
    setMessage(message.slice(0, from) + emoji + message.slice(to));
    setMentionQuery(null);
    onTyping?.();
    editorRef.current?.focus();
  };
  const stopBrowserDictationForDraft = () => {
    if (!minimal || !isListening) return;
    const recognition = recognitionRef.current;
    if (recognition) {
      // A late result from the old recording could replace the edited draft.
      recognition.onresult = null;
      recognition.stop();
    }
    mic?.stop();
    setIsListening(false);
  };

  // The face just drawn from what was typed, so one Backspace gives the typing back.
  const drawn = useRef<{ from: Draft; to: Draft } | null>(null);
  const typed = (wrote: string, caret: number) => {
    if (pendingMentionSubmission.current) return;
    stopBrowserDictationForDraft();
    let draft = { text: wrote, caret };
    if (roomId) {
      const last = drawn.current;
      drawn.current = null;
      const face = withEmoji(message, draft);
      const undone =
        last !== null &&
        message === last.to.text &&
        wrote.length < message.length &&
        caret < last.to.caret;
      if (face) {
        drawn.current = { from: draft, to: face };
        draft = face;
      } else if (undone) draft = last.from;
      if (draft.text !== wrote) caretAfterPick.current = draft.caret;
    }
    const { text, caret: at } = draft;
    cleared.current = text ? "" : message;
    setMessage(text);
    setMentionQuery(mentionAt(text, at));
    if (text.trim()) onTyping?.();
  };

  const needsConsent = roomConsentRequired?.(mentions);
  const needsRecipient = missingRecipient && !mentions.some((item) => item.kind === "participant");
  const full = mentions.length >= MAX_MENTIONS;
  const pickMention = (item: Mentionable) => {
    if (mentionQuery === null) return;
    if (item.kind === "project") {
      // Not a word in the message: the chat moves into the project, and the
      // `@` typed to find it goes.
      setMentionQuery(null);
      const rest = message.slice(mentionQuery.start + 1 + mentionQuery.query.length);
      setMessage(message.slice(0, mentionQuery.start) + rest.replace(/^ /, ""));
      caretAfterPick.current = mentionQuery.start;
      onPickProject?.(item.id);
      return;
    }
    if (full && !mentions.includes(item)) return;
    setMentionQuery(null);
    const next = insertMention(message, mentionQuery, item);
    setMessage(next.text);
    caretAfterPick.current = next.caret;
    setPicked(mentions.includes(item) ? mentions : [...mentions, item]);
  };
  // Picked from the `+`: the same mention, put where the caret was.
  const addMention = (item: Mentionable) => {
    if (full && !mentions.includes(item)) return;
    // A room's message asks nobody until it names an agent, so the first thing
    // picked from one names it too.
    const agent =
      askedAgentId === null ? participants?.find((one) => one.id === offeringAgentId) : undefined;
    const adding = [agent, item].filter((one) => one !== undefined);
    const next = { text: message, caret: editorRef.current?.selection()?.to ?? message.length };
    for (const one of adding) {
      const { text, caret: at } = next;
      const lead = at > 0 && !/\s/.test(text[at - 1] ?? "") ? " " : "";
      Object.assign(
        next,
        insertMention(
          `${text.slice(0, at)}${lead}@${text.slice(at)}`,
          { start: at + lead.length, query: "" },
          one,
        ),
      );
    }
    setMentionQuery(null);
    setMessage(next.text);
    caretAfterPick.current = next.caret;
    setPicked([...mentions, ...adding.filter((one) => !mentions.includes(one))]);
    editorRef.current?.focus({ preventScroll: true });
  };
  const [toConnect, setToConnect] = useState<McpCatalogEntry | null>(null);
  const offers = OFFERED_KINDS.flatMap(({ kind, label, icon }) => {
    // An agent the person cannot name here is one whose things they cannot ask for.
    if (askedAgentId === null && !participants?.some((one) => one.id === offeringAgentId))
      return [];
    const items = offered.items.filter((item) => item.kind === kind);
    const connecting = kind === "mcp" && mainChat && offeringAgentId !== null;
    if (items.length === 0 && !connecting) return [];
    return [
      {
        key: kind,
        icon,
        label: nav(label),
        inSheet: true,
        panel: (close: () => void) => (
          <MentionPanel
            items={items}
            onPick={(item) => {
              close();
              addMention(item);
            }}
            more={
              connecting
                ? (query) => (
                    <ConnectionsToAdd
                      query={query}
                      had={items}
                      onForm={(entry) => {
                        close();
                        setToConnect(entry);
                      }}
                    />
                  )
                : undefined
            }
          />
        ),
      },
    ];
  });
  const canRegenerate = slashContext?.regenerateLast !== undefined;
  // The palette before the user's own commands have loaded: the built-ins, with their
  // copy resolved here because the registry holds keys (#446).
  const allCommands = useMemo(
    () =>
      (commands ?? BUILTIN_COMMANDS.map((command) => resolveBuiltin(command, tCommands))).filter(
        ({ name, source }) => name !== "regen" || source !== "builtin" || canRegenerate,
      ),
    [commands, tCommands, canRegenerate],
  );
  const filteredCommands = useMemo(
    () => (showPalette ? searchCommands(allCommands, message) : []),
    [showPalette, message, allCommands],
  );

  // Back to the first suggestion whenever the list underneath the cursor
  // changes, during render - an effect would highlight the old row for a frame.
  // Watching the whole draft while the slash menu is closed causes a second
  // render on every keystroke, even when the highlighted choice is already 0.
  if (useChanged(showPalette ? `${filteredCommands.length}|${message}` : null)) setPaletteIndex(0);

  useEffect(() => {
    // Phones enter writing deliberately, rather than reopening the keyboard
    // on arrival or when a reply finishes while the person is reading.
    if (
      !isProcessing &&
      !isUploading &&
      !touchKeyboard() &&
      document.activeElement === document.body
    )
      editorRef.current?.focus({ preventScroll: true });
  }, [isProcessing, isUploading]);

  const clearSentDraft = useCallback(() => {
    haptic("selection");
    // The dock keeps focus through a tap. Release it only once the draft is sent.
    if (touchKeyboard()) editorRef.current?.blur();
    cleared.current = message;
    setMessage("");
    setAttachedFiles([]);
  }, [message]);

  const runSlashCommand = useCallback(
    (cmd: SlashCommand) => {
      if (cmd.action.kind === "client") {
        cmd.action.run(slashContext!);
        cleared.current = message;
        setMessage("");
        return;
      }
      if (missingRecipient) return;
      // send-as-message - replace the slash with the canned prompt and send
      // through the normal flow so it lands as a regular user turn.
      const files = attachedFiles.length > 0 ? attachedFiles.map((a) => a.file) : undefined;
      onSend(
        cmd.action.replaceWith,
        files?.map((f) => f.id),
        files,
      );
      clearSentDraft();
    },
    [attachedFiles, clearSentDraft, message, missingRecipient, onSend, slashContext],
  );

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (dictating || pendingMentionSubmission.current || waitingForMention) return;
    if (showPalette && filteredCommands[paletteIndex]) {
      runSlashCommand(filteredCommands[paletteIndex]);
      return;
    }
    const trimmed =
      minimal && isListening ? message.replaceAll("\u200B", "").trim() : message.trim();
    if (!trimmed && attachedFiles.length === 0) return;
    if (needsRecipient || disabled || isUploading || isReading) return;
    if (needsConsent) {
      toast.error(consent("required"));
      return;
    }

    if (roomId && attachedFiles.length) {
      if (attachedFiles.length > 20) {
        toast.error(t("roomFileLimit"));
        return;
      }
    }

    stopBrowserDictationForDraft();
    const files = attachedFiles.length > 0 ? attachedFiles.map((a) => a.file) : undefined;
    // A long paste becomes a file, but it is what the person wrote: sent on its
    // own it is the request, not a document to analyse.
    const onlyPasted = attachedFiles.length > 0 && attachedFiles.every((a) => a.pasted);
    const box = e.currentTarget.closest(".composer-box");
    const send = (sent: Mentionable[]) => {
      const text = roomId ? trimmed : trimmed || t(onlyPasted ? "followPasted" : "analyzeFiles");
      launchMessage(text, box);
      onSend(
        text,
        files?.map((f) => f.id),
        files,
        sent.length > 0 ? sent : undefined,
      );
      clearSentDraft();
      setPicked([]);
      setMentionQuery(null);
    };
    if (confirmMentions && mentions.some((mention) => mention.kind === "member")) {
      // Whoever cannot open the chat yet is asked about first; a cancel keeps
      // the message where it was written.
      pendingMentionSubmission.current = true;
      setConfirmingMentions(true);
      void confirmMentions(mentions)
        .then((sent) => {
          if (sent !== null) send(sent);
        })
        .finally(() => {
          pendingMentionSubmission.current = false;
          setConfirmingMentions(false);
        });
      return;
    }
    send(mentions);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (pendingMentionSubmission.current) return;
    // The note under the box saying the text landed goes with the next key.
    if (recorder?.state.inserted && movesOn(e.key)) recorder.actions.dismissInserted();
    if (dictating) {
      // Enter finishes the recording rather than sending; Escape is the form's.
      if (e.key === "Enter") {
        e.preventDefault();
        if (phase === "recording") recorder?.actions.stop();
      }
      return;
    }
    if (
      !disabled &&
      !message &&
      cleared.current &&
      (e.metaKey || e.ctrlKey) &&
      !e.shiftKey &&
      !e.altKey &&
      e.key.toLowerCase() === "z"
    ) {
      e.preventDefault();
      setMessage(cleared.current);
      cleared.current = "";
      return;
    }
    if (mentionOpen) {
      if (e.key === "Escape") {
        e.preventDefault();
        setMentionQuery(null);
        return;
      }
      if (mentionMatches.length > 0) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          setMentionIndex((mentionIndex + 1) % mentionMatches.length);
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          setMentionIndex((mentionIndex - 1 + mentionMatches.length) % mentionMatches.length);
          return;
        }
        if (e.key === "Enter" || e.key === "Tab") {
          e.preventDefault();
          const item = mentionMatches[mentionIndex];
          if (item) pickMention(item);
          return;
        }
      }
    }
    if (showPalette && filteredCommands.length > 0) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setPaletteIndex((i) => (i + 1) % filteredCommands.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setPaletteIndex((i) => (i - 1 + filteredCommands.length) % filteredCommands.length);
        return;
      }
      if (e.key === "Tab") {
        // Tab autocompletes to the highlighted command name.
        e.preventDefault();
        const cmd = filteredCommands[paletteIndex];
        if (cmd) setMessage("/" + cmd.name + " ");
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        cleared.current = message;
        setMessage("");
        return;
      }
    }
    if (e.key === "Escape" && replyTo) {
      // One Escape at a time: the panel around it stays open.
      e.stopPropagation();
      e.preventDefault();
      cancelReply();
      return;
    }
    // On a touch keyboard Enter is a new line, as in every messaging app: there
    // is no Shift to hold for one, and the send button is a thumb away (#2066).
    // Ctrl or Command with it always sends; Enter alone does unless turned off.
    const sends =
      e.ctrlKey || e.metaKey || (useChatReadingStore.getState().enterSends && !touchKeyboard());
    if (e.key === "Enter" && !e.shiftKey && sends) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  // Through a ref: `useMicrophone` answers a new object every render, and a stop
  // that changed with it was handed to the page on every render while the browser
  // listened - which re-rendered this, which handed it over again, without end.
  const micRef = useRef(mic);
  useLayoutEffect(() => {
    micRef.current = mic;
  });
  const stopListening = useCallback<StopBrowserDictation>(
    (mode) => {
      const recognition = recognitionRef.current;
      if (mode === "abort" && recognition) {
        // A call takes over the microphone. Keep the text already shown and
        // discard any recognition events still in flight.
        recognitionRef.current = null;
        recognition.onresult = null;
        recognition.onend = null;
        recognition.onerror = null;
        recognition.abort();
        setMessage((previous) => previous.replaceAll("\u200B", ""));
      } else {
        recognition?.stop();
      }
      micRef.current?.stop();
      setIsListening(false);
      if (mode !== "abort" && minimal && !touchKeyboard())
        editorRef.current?.focus({ preventScroll: true });
    },
    [minimal],
  );
  useEffect(() => {
    onListeningChange?.(isListening ? stopListening : null);
  }, [isListening, stopListening, onListeningChange]);

  const toggleMic = useCallback(() => {
    if (isListening) {
      recognitionRef.current?.stop();
      mic?.stop();
      setIsListening(false);
      return;
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      toast.info(t("voiceUnsupported"));
      return;
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = navigator.language || "en-US";

    let finalTranscript = "";

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        if (!result) continue;
        if (result.isFinal) {
          finalTranscript += result[0]?.transcript ?? "";
        } else {
          interim += result[0]?.transcript ?? "";
        }
      }
      setMessage(() => {
        return finalTranscript + (interim ? "\u200B" + interim : "");
      });
    };

    recognition.onend = () => {
      setIsListening(false);
      mic?.stop();
      setMessage((prev) => prev.replace(/\u200B/g, ""));
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      setIsListening(false);
      mic?.stop();
      const failure = browserSpeechFailure(event.error, window.isSecureContext);
      if (failure === null) return;
      if (failure === "generic") {
        toast.error(t("speechError"));
        return;
      }
      const notify = failure === "noSpeech" ? toast.info : toast.error;
      notify(t(`speech.${failure}.title`), { description: t(`speech.${failure}.body`) });
    };

    recognitionRef.current = recognition;
    recognition.start();
    // A second capture, for the glow only. The Web Speech API analyses its own
    // audio and hands back text without ever exposing a stream, so there is
    // nothing to share; this one is read for its level and never recorded, and
    // a browser that refuses it leaves the dictation working.
    void mic?.start();
    setIsListening(true);
    finalTranscript = message;
  }, [isListening, message, mic]);

  // A shortcut's "Dictate": the microphone pressed for the person, once - the
  // caret taken as the request arrives, the recording started after. The
  // Recording engines only. Browser recognition needs a fresh user gesture.
  const startsDictating = dictateNow && recorder !== null && !disabled;
  if (useChanged(startsDictating) && startsDictating) {
    setCaret({ from: message.length, to: message.length, text: message });
  }
  const dictateOnRequest = useEffectEvent(() => {
    onDictateStarted?.();
    if (startsDictating) void recorder.actions.start();
  });
  useEffect(() => {
    if (dictateNow) dictateOnRequest();
  }, [dictateNow]);

  // File upload to backend - shared by the file picker, drag-and-drop and paste.
  const accept = roomId ? ACCEPTED + ",.mp4,.webm,.mp3,.m4a,.wav,.ogg,.opus" : ACCEPTED;
  const containerEndpoint = roomId
    ? null
    : containerProjectId
      ? `/projects/${containerProjectId}/files/parts`
      : containerConversationId
        ? `/conversations/${containerConversationId}/workspace/parts`
        : null;
  const activeEndpoint = useRef(containerEndpoint);
  useEffect(() => {
    activeEndpoint.current = containerEndpoint;
    return () => {
      activeEndpoint.current = null;
    };
  }, [containerEndpoint]);
  const uploadFiles = useCallback(
    async (files: File[], { pasted = false }: { pasted?: boolean } = {}) => {
      const share =
        !containerProjectId ||
        !files.some((file) => file.size > DIRECT_UPLOAD_BYTES) ||
        window.confirm(t("shareLarge", { project: project?.name ?? "" }));
      const accepted = files.filter((file) => {
        if (file.size > DIRECT_UPLOAD_BYTES && containerEndpoint) return share;
        if (file.size <= chatMaxUploadSizeMb * 1024 * 1024) return true;
        toast.error(t("fileTooLarge", { file: file.name, max: chatMaxUploadSizeMb }));
        return false;
      });
      if (accepted.length === 0) return;

      // Every accepted file gets its card before the first request goes out, so
      // dropping four files shows four cards rather than one that moves along
      // the row. The key is a counter: two files can share a name and a size.
      const queued = accepted.map((file) => {
        const key = pendingKey.current++;
        const imageUrl =
          file.size <= DIRECT_UPLOAD_BYTES && isRenderSafeImage(file.type)
            ? URL.createObjectURL(file)
            : undefined;
        if (imageUrl) pendingPreviews.current.set(key, imageUrl);
        return { key, name: file.name, size: file.size, imageUrl };
      });
      setPending((prev) => [...prev, ...queued]);

      // An agent brought in with `@` answers this message, so its reader reads the
      // files; it is a published agent, never the draft under test (Codex on #3991).
      const answering = mentions.find((mention) => mention.kind === "participant");
      const readerAgentId = answering?.id ?? agentId;
      const readerDraft = answering ? false : mentionsFromDraft;

      const organizationId = containerEndpoint ? useOrgStore.getState().activeOrgId : null;
      for (const [i, file] of accepted.entries()) {
        try {
          if (containerEndpoint && file.size > DIRECT_UPLOAD_BYTES) {
            const key = queued[i]!.key;
            const path = await uploadWorkspaceFile(containerEndpoint, file, file.name, {
              organizationId,
              failed: t("uploadFailed"),
              onPercent: (percent) =>
                setPending((items) =>
                  items.map((item) =>
                    item.key === key ? { ...item, percent: percent ?? 0 } : item,
                  ),
                ),
            });
            if (
              activeEndpoint.current === containerEndpoint &&
              useOrgStore.getState().activeOrgId === organizationId
            ) {
              setMessage((current) =>
                [current.trimEnd(), JSON.stringify(path)].filter(Boolean).join("\n"),
              );
            }
            continue;
          }
          const result = roomId
            ? await apiClient.upload<FileUploadResponse>(`/rooms/${roomId}/files`, file)
            : await uploadFile(file, readerAgentId, readerDraft);
          setAttachedFiles((prev) => [...prev, { file: result, pasted }]);
        } catch (err) {
          toast.error(`${file.name}: ${getErrorMessage(err, tErrors, t("uploadFailed"))}`);
        } finally {
          const key = queued[i]!.key;
          const url = pendingPreviews.current.get(key);
          if (url) {
            URL.revokeObjectURL(url);
            pendingPreviews.current.delete(key);
          }
          setPending((prev) => prev.filter((p) => p.key !== queued[i]!.key));
        }
      }
    },
    [
      agentId,
      mentions,
      mentionsFromDraft,
      chatMaxUploadSizeMb,
      t,
      tErrors,
      containerEndpoint,
      containerProjectId,
      roomId,
      project?.name,
    ],
  );

  const [alreadyTaken] = useState(() =>
    incoming !== null && TAKEN.has(incoming) ? incoming.id : null,
  );
  const attachedIncoming = useRef(alreadyTaken);
  useEffect(() => {
    if (
      textOnly ||
      confirmingMentions ||
      incoming === null ||
      attachedIncoming.current === incoming.id
    )
      return;
    attachedIncoming.current = incoming.id;
    TAKEN.add(incoming);
    void uploadFiles(incoming.files);
    if (incoming.text) editorRef.current?.focus({ preventScroll: true });
  }, [textOnly, confirmingMentions, incoming, uploadFiles]);

  // The phone app (#2097): a tile in "+" opens the app's own picker for it,
  // and opening the chat offers a photo taken a moment ago - both drawn by the
  // app, which hands over only what the person tapped.
  const onPhone = isMobileShell(useShell());
  const tShare = useTranslations("mobile.share");
  const common = useTranslations("common");
  const [failedPicker, setFailedPicker] = useState<AttachSource | null>(null);
  const takeFromPhone = useCallback(
    (chosen: SharedContent | null) => {
      if (chosen === null) return;
      if (chosen.refused.length > 0) {
        toast.warning(tShare("notAttached", { names: chosen.refused.join(", ") }));
      }
      if (chosen.files.length > 0) void uploadFiles(chosen.files);
    },
    [tShare, uploadFiles],
  );
  const attach = (source: AttachSource = "files") => {
    const input = fileInputRef.current;
    if (!onPhone && input) {
      // One input, told each time what to offer: a phone's browser opens the
      // camera for `capture` and its photos for `image/*`.
      input.accept = source === "files" ? (containerEndpoint ? "" : accept) : "image/*";
      if (source === "camera") input.setAttribute("capture", "environment");
      else input.removeAttribute("capture");
      input.click();
      return;
    }
    setFailedPicker(null);
    openAttachSheet(source)
      .then(takeFromPhone)
      .catch((error: unknown) => {
        reportShellFailure("could not open the attach sheet", error);
        setFailedPicker(source);
      });
  };
  // The words that came with them, once per hand-off and after whatever is
  // already typed - written during render, as state that follows a prop is.
  const [wroteIncoming, setWroteIncoming] = useState(alreadyTaken);
  if (!confirmingMentions && incoming?.text && wroteIncoming !== incoming.id) {
    const text = incoming.text;
    setWroteIncoming(incoming.id);
    setMessage((typed) => (typed.trim() ? `${typed.trimEnd()}\n${text}` : text));
  }

  /**
   * A pasted file or picture is attached, and a paste long enough to be a
   * document becomes one.
   *
   * A screenshot or a file copied in Finder arrives as clipboard files, which
   * the textarea ignores - Ctrl+V did nothing. They are attached as if picked.
   *
   * Pasting a wiki page into the textarea pushed the question somebody was
   * writing off the screen and left the transcript one enormous bubble. Past
   * `PASTE_AS_FILE_CHARS` it is uploaded as a `text/plain` file instead and the
   * textarea is left alone, so the question gets typed beside it.
   */
  const handlePaste = useCallback(
    (e: React.ClipboardEvent<HTMLElement>) => {
      if (pendingMentionSubmission.current) {
        e.preventDefault();
        return;
      }
      if (textOnly) return;
      const pastedFiles = Array.from(e.clipboardData.files);
      if (pastedFiles.length > 0) {
        e.preventDefault();
        void uploadFiles(pastedFiles);
        return;
      }
      const text = e.clipboardData.getData("text/plain");
      if (text.length <= PASTE_AS_FILE_CHARS) return;
      e.preventDefault();
      const day = new Date().toISOString().slice(0, 10);
      void uploadFiles([new File([text], `pasted-${day}.txt`, { type: "text/plain" })], {
        pasted: true,
      });
    },
    [textOnly, uploadFiles],
  );

  const handleFileSelect = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      // `e.target.files` is the input's own live `FileList`, not a copy of one:
      // resetting the input empties that same object in place, so the array has
      // to be built *before* the reset. Reading it after meant `Array.from` saw
      // an empty list and the upload returned at its own empty guard - no card,
      // no toast, no request, on every pick through the picker. jsdom does not
      // reproduce the clear, so the unit suite stayed green throughout.
      const files = Array.from(e.target.files ?? []);
      // Cleared unconditionally, and before the early return: picking the same
      // file twice in a row has to fire `change` again, which is what somebody
      // does after a refusal they have since fixed.
      e.target.value = "";
      if (files.length === 0) return;
      await uploadFiles(files);
    },
    [uploadFiles],
  );

  // Anywhere on the page, not onto the composer. The strip somebody had to hit
  // was a few centimetres tall, and missing it was not a no-op - the browser's
  // default for a dropped file is to open it, so the tab left the conversation.
  // Nothing is accepted while the composer is disabled or takes words alone,
  // and the overlay not appearing is what says so.
  const { isDragging, dropArea: overlayArea } = useFileDrop({
    area: dropArea,
    onFiles: (files) => void uploadFiles(files),
    // Words alone go from here: a file taken would be dropped again at Send.
    disabled: disabled || confirmingMentions || textOnly,
  });

  const removeFile = (fileId: string) => {
    setAttachedFiles((prev) => prev.filter((a) => a.file.id !== fileId));
  };

  const hasDraft = message.trim().length > 0 || attachedFiles.length > 0;
  const showPrimary = canStop || isProcessing || hasDraft;
  const primary = canStop && onStop ? "stop" : isProcessing ? "busy" : showPrimary ? "send" : "mic";
  const answerTick = useAnswerTick(Boolean(canStop), undoScope) && answered && !hasDraft;
  const showCall = mainChat && primary === "mic" && Boolean(idleSlot) && !disabled && !isUploading;
  const showDictate = mainChat && (showCall || primary === "send");
  const toggleDictation = recorder ? startDictation : toggleMic;
  const micLabel = isListening ? t("stopRecording") : t("voiceInput");
  const stopLabel = stopDisabled
    ? t("stopping")
    : isFollowingOtherTurn
      ? t("stopFollowing")
      : t("stopGenerating");
  const primaryLabel =
    primary === "mic"
      ? micLabel
      : primary === "stop"
        ? stopLabel
        : isReading
          ? t("waitingForAttachments")
          : t("send");
  const sendDisabled =
    needsRecipient ||
    disabled ||
    isUploading ||
    isReading ||
    confirmingMentions ||
    waitingForMention ||
    !hasDraft;

  const stopButtonRef = useRef<HTMLButtonElement>(null);
  const sendHadFocus = useRef(false);
  const sendButtonRef = useCallback((button: HTMLButtonElement | null) => {
    if (!button) return;
    // Ref cleanup runs before React removes Send and the browser drops focus.
    return () => {
      sendHadFocus.current = document.activeElement === button;
    };
  }, []);
  useLayoutEffect(() => {
    // Hand off only to a Stop mounted in this commit, not one in a later turn.
    if (sendHadFocus.current && document.activeElement === document.body)
      stopButtonRef.current?.focus({ preventScroll: true });
    sendHadFocus.current = false;
  });

  // Behind the `+`, so the row keeps to what every message needs.
  const tools = useComposerTools({
    roomId: roomTools && !disabled && !confirmingMentions ? roomId : undefined,
    draft: message,
    mentions,
    hasFiles: attachedFiles.length > 0,
    onScheduled: () => {
      clearSentDraft();
      setPicked([]);
    },
  });

  const editor = {
    ref: editorRef,
    value: message,
    onChange: typed,
    placeholder: offline
      ? t("reconnecting")
      : (placeholder ?? t("placeholder", { agent: agentName ?? "none" })),
    disabled,
    readOnly: dictating || confirmingMentions,
  };
  const enterKeyHint = touchKeyboard() ? "enter" : "send";

  return (
    <form
      onSubmit={handleSubmit}
      aria-busy={confirmingMentions || undefined}
      onKeyDown={(e) => {
        // From the box or from the bar, wherever focus is while dictating.
        if (dictating && e.key === "Escape") {
          e.preventDefault();
          recorder?.actions.cancel();
        }
      }}
      className="chat-input-form relative"
      data-main-composer={mainChat || undefined}
      data-room-composer={roomMentions || undefined}
      data-drafting={drafting || undefined}
    >
      <span role="status" aria-live="polite" className="sr-only">
        {announcement}
      </span>
      {needsConsent && <AiConsentGate>{null}</AiConsentGate>}
      {failedPicker && (
        <div
          role="alert"
          className="text-destructive-ink flex flex-wrap items-center gap-2 px-2 text-sm"
        >
          <span className="min-w-32 flex-1">{tShare("pickerFailed")}</span>
          <Button
            type="button"
            variant="outline"
            className="min-h-12"
            disabled={disabled || isUploading || confirmingMentions}
            onClick={() => attach(failedPicker)}
          >
            {common("retry")}
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="min-h-12"
            onClick={() => setFailedPicker(null)}
          >
            {common("close")}
          </Button>
        </div>
      )}
      <FileDropOverlay
        area={overlayArea}
        active={isDragging}
        title={t("dropFilesAttach")}
        hint={
          containerEndpoint ? t("containerDrop") : t("dropMaxSize", { max: chatMaxUploadSizeMb })
        }
      />
      {mentionOpen && (
        <MentionPalette
          items={mentionMatches}
          more={mentionOffer.more}
          selectedIndex={mentionIndex}
          onSelectIndex={setMentionIndex}
          onPick={pickMention}
          labels={
            roomMentions
              ? {
                  menu: t("mention"),
                  agent: nav("agents"),
                  loading: common("loading"),
                  failed: tErrors("requestFailed"),
                  nothing: nav("noMatches"),
                }
              : undefined
          }
          isLoading={loadingMentions}
          failed={offered.isError}
          full={full ? MAX_MENTIONS : undefined}
        />
      )}
      {showPalette && (
        <SlashCommandPalette
          commands={filteredCommands}
          query={message}
          selectedIndex={paletteIndex}
          onSelectIndex={setPaletteIndex}
          onPick={runSlashCommand}
        />
      )}
      {(attachedFiles.length > 0 || isUploading) &&
        into(
          attachmentSlot,
          <AttachmentRow count={attachedFiles.length + pending.length}>
            {attachedFiles.map(({ file, pasted }) => (
              <AttachmentCard
                key={file.id}
                file={file}
                pasted={pasted}
                onRead={finishReading}
                onRemove={() => removeFile(file.id)}
              />
            ))}
            {pending.map((p) => (
              <PendingAttachmentCard
                key={p.key}
                name={p.name}
                size={p.size}
                imageUrl={p.imageUrl}
                percent={p.percent}
              />
            ))}
          </AttachmentRow>,
        )}

      {roomId && <RoomLinks roomId={roomId} text={message} draft />}
      {replyTo && (
        <div className="chat-input-reply">
          <ReplyingTo
            reply={replyTo}
            onCancel={() => {
              cancelReply();
              if (touchKeyboard()) editorRef.current?.blur();
              else editorRef.current?.focus({ preventScroll: true });
            }}
          />
        </div>
      )}

      <LocalAgentChip />

      <div className="chat-input-line contents">
        {/* Plain text with real chips in it: a picked mention and a settled
          address are drawn as what they name, and the message is still the
          one string it always was. */}
        <div className="chat-input-editor min-w-0" data-floating-editor={mainChat || undefined}>
          <ComposerEditor
            {...editor}
            dictated={mainChat ? placeCaret : null}
            listening={mainChat && isListening}
            mentions={mentions}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            enterKeyHint={enterKeyHint}
          />
        </div>
        {/* `min-w-0` and a shrinkable right group: at 390px the controls used to
          run 27px past the composer's own edge, measured on an iPhone 15. */}
        {/* Inert rather than hidden while dictating: the composer does not change
          under the page's dictation pill, and the agent the recording goes to
          must not change under it either. */}
        <div className="chat-input-actions flex items-center gap-2 pt-0.5 pb-1" inert={dictating}>
          <input
            ref={fileInputRef}
            type="file"
            onChange={handleFileSelect}
            accept={containerEndpoint ? undefined : accept}
            multiple
            className="hidden"
          />
          <ComposerSheet
            onAttach={textOnly ? undefined : attach}
            // Offer dictation in the menu only while its button is absent.
            onVoice={primary === "mic" || showDictate ? undefined : toggleDictation}
            onProject={onProject}
            projectPanel={projectPanel}
            project={project}
            offers={offers}
            call={call}
            extra={tools.actions}
            phoneRows={phoneRows}
            disabled={disabled || isUploading || confirmingMentions}
          />
          {tools.dialogs}
          <ConnectOwnServerDialog
            entry={toConnect}
            onClose={() => setToConnect(null)}
            keepThisTab
          />
          {roomId && !disabled && !confirmingMentions && (
            <ReactionPicker
              label={t("insertEmoji")}
              mine={new Set()}
              onPick={insertEmoji}
              onOpenChange={(open) => {
                if (open) emojiRange.current = editorRef.current?.selection() ?? null;
              }}
              className="text-muted-foreground hover:bg-control hover:text-foreground grid size-9 shrink-0 place-items-center rounded-full [&_svg]:size-4"
            />
          )}
          {controlsSlot ? (
            <div className="chat-input-selection flex min-w-0 items-center gap-1">
              {controlsSlot}
            </div>
          ) : null}

          <div className="chat-input-send relative ml-auto flex shrink-0 items-center gap-1">
            {actionsSlot}
            {showDictate && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={micLabel}
                title={micLabel}
                disabled={disabled || dictating || confirmingMentions}
                onClick={toggleDictation}
                className="chat-input-dictate text-muted-foreground size-9 shrink-0 rounded-full"
              >
                <Mic aria-hidden />
              </Button>
            )}
            {hasDraft && canStop && onStop && (
              <Button
                type="submit"
                variant="ghost"
                size="icon"
                aria-label={t("send")}
                disabled={sendDisabled || dictating}
                className="chat-input-primary group size-9 shrink-0 rounded-full"
              >
                <span className={PRIMARY_ACTION_FACE} aria-hidden>
                  <ArrowUp className="composer-primary-glyph stroke-[2.5]" />
                </span>
              </Button>
            )}
            {/* Give Stop a separate DOM identity in both layouts. If a turn ends
              between pointer-down and pointer-up, that click must not submit. */}
            {showCall ? (
              idleSlot
            ) : minimal ? (
              <Button
                key={primary === "stop" ? "stop" : "primary"}
                ref={primary === "stop" ? stopButtonRef : primary === "send" ? sendButtonRef : null}
                type={primary === "send" ? "submit" : "button"}
                variant="ghost"
                size="icon"
                onClick={
                  primary === "mic" ? toggleDictation : primary === "stop" ? onStop : undefined
                }
                disabled={
                  primary === "mic"
                    ? disabled
                    : primary === "stop"
                      ? stopDisabled
                      : primary === "busy" || sendDisabled
                }
                aria-label={primaryLabel}
                title={primaryLabel}
                className="chat-input-primary group relative size-9 shrink-0 rounded-full hover:bg-transparent active:bg-transparent"
              >
                <span
                  className={cn(PRIMARY_ACTION_FACE, "composer-action-face rounded-full")}
                  aria-hidden
                >
                  {primary === "stop" && !stopDisabled ? (
                    <RunRing className="composer-running-ring" />
                  ) : (
                    primaryRing
                  )}
                  <span className="composer-action-icon" data-active={primary === "mic"}>
                    {isListening ? (
                      <MicOff className="composer-primary-glyph stroke-[2.25]" />
                    ) : (
                      <Mic className="composer-primary-glyph stroke-[2.25]" />
                    )}
                  </span>
                  <span className="composer-action-icon" data-active={primary === "send"}>
                    <ArrowUp className="composer-primary-glyph stroke-[2.5]" />
                  </span>
                  {primary === "stop" && !stopDisabled && (
                    <span className="size-3 rounded-[3px] bg-current" />
                  )}
                  {(primary === "busy" || (primary === "stop" && stopDisabled)) && (
                    <Spinner className="size-4" />
                  )}
                </span>
              </Button>
            ) : (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={toggleDictation}
                disabled={disabled}
                className="h-9 w-9 shrink-0"
                title={micLabel}
                aria-label={micLabel}
              >
                {isListening ? (
                  <MicOff className="text-destructive motion-safe:animate-pulse" />
                ) : (
                  <Mic className="text-muted-foreground" />
                )}
              </Button>
            )}
            {!minimal && (
              <>
                {canStop && onStop ? (
                  <Button
                    key="stop"
                    ref={stopButtonRef}
                    type="button"
                    size="icon"
                    onClick={onStop}
                    disabled={stopDisabled}
                    variant="ghost"
                    className="chat-input-primary group h-9 w-9 shrink-0 rounded-lg hover:bg-transparent active:bg-transparent"
                    title={stopLabel}
                  >
                    <span className={cn(PRIMARY_ACTION_FACE, "relative")} aria-hidden>
                      {stopDisabled ? (
                        <Spinner className="size-4" />
                      ) : (
                        <>
                          <RunRing className="composer-running-ring" />
                          <span className="size-3 rounded-[3px] bg-current" />
                        </>
                      )}
                    </span>
                    <span className="sr-only">{stopLabel}</span>
                  </Button>
                ) : idleSlot && !isProcessing && !message.trim() && attachedFiles.length === 0 ? (
                  idleSlot
                ) : (
                  <Button
                    ref={sendButtonRef}
                    type="submit"
                    size="icon"
                    variant="ghost"
                    className="chat-input-primary group shrink-0 hover:bg-transparent active:bg-transparent"
                    disabled={sendDisabled}
                    title={isReading ? t("waitingForAttachments") : undefined}
                  >
                    <span className={PRIMARY_ACTION_FACE} aria-hidden>
                      {isProcessing ? (
                        <Spinner className="size-4" />
                      ) : (
                        <ArrowUp className="composer-primary-glyph stroke-[2.5]" />
                      )}
                    </span>
                    <span className="sr-only">
                      {isReading ? t("waitingForAttachments") : t("send")}
                    </span>
                  </Button>
                )}
              </>
            )}
            {answerTick && (
              // Over the button, not in its place: whatever stands there next can
              // already be pressed.
              <span
                aria-hidden
                data-answer-tick
                className={cn(
                  PRIMARY_ACTION_FACE,
                  "composer-answer-tick pointer-events-none absolute right-0 bottom-0",
                  minimal && "rounded-full",
                )}
              >
                <Check className="composer-primary-glyph stroke-[2.5]" />
              </span>
            )}
          </div>
        </div>
      </div>
    </form>
  );
}
