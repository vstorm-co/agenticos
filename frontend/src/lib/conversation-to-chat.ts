import type { McpAppData } from "./mcp-apps-api";
import { settleText } from "./turn-timeline";
import { storedUsage } from "./message-usage";
import { isProblem } from "./runs/filter-params";
import type { MentionKind, Mentionable } from "@/types/mention";
import type {
  ChannelAccount,
  ChatMessage,
  ChatMessageFile,
  ChatPerson,
  MessagePart,
  MessageReply,
  ReactionGroup,
  SteerSender,
  ToolCall,
  ToolUIVisibilityStamp,
  TurnFileSource,
} from "@/types";

/**
 * Shape of a persisted message as returned by the backend (MessageRead).
 * Both the conversation history endpoint and the public demo endpoint return this.
 */
export interface RawToolCall {
  tool_call_id: string;
  tool_name: string;
  tool_id?: string | null;
  presentation_kind?: "draft" | "generic" | "platform" | null;
  ui_visibility?: ToolUIVisibilityStamp | null;
  args: Record<string, unknown>;
  result?: unknown;
  status: string;
  mcp_app?: McpAppData | null;
  approval_id?: string | null;
  decided_via?: ToolCall["decided_via"];
  plan_approval_id?: string | null;
}

/** The chat account a message came from - see `MessageAuthor` in the backend schemas. */
export interface RawMessageAuthor {
  platform: string;
  display_name?: string | null;
  username?: string | null;
  user_id?: string | null;
}

/** Who wrote a `steer` entry - see `SteerSender` in the backend schemas. */
export interface RawSteerSender {
  sender?: ChatPerson | null;
  sender_gone?: boolean;
  author?: RawMessageAuthor | null;
}

/** One entry of a stored timeline - see `MessagePart` in the backend schemas. */
export interface RawMessagePart {
  setup_agent_id?: string | null;
  type:
    | "text"
    | "thinking"
    | "tool"
    | "ask_user"
    | "steer"
    | "mention"
    | "workflow_run"
    | "phone_call"
    | "model_setup"
    | "room_event";
  file_source?: TurnFileSource | null;
  text?: string | null;
  /** For a `mention` entry on a user turn (#2189). */
  mention_kind?: MentionKind | null;
  mention_id?: string | null;
  tool_call_id?: string | null;
  question?: string | null;
  answer?: string | null;
  asked_by?: string | null;
  run_id?: string | null;
  phone_call_id?: string | null;
  workflow_id?: string | null;
  workflow_name?: string | null;
  status?: string | null;
  error?: string | null;
}

export interface RawMessage {
  room_removed?: boolean;
  client_message_id?: string | null;
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  /** The configured agent that answered. Null for the general assistant. */
  agent_id?: string | null;
  /** The run that produced this turn. Null for a turn written outside one. */
  run_id?: string | null;
  run_step_names?: string[];
  run_status?: string | null;
  run_error?: string | null;
  run_waiting_reason?: string | null;
  run_duration_ms?: number | null;
  run_started_at?: string | null;
  /** The version number of the frozen spec that produced it. */
  agent_version?: number | null;
  tool_calls?: RawToolCall[] | null;
  thinking?: string | null;
  /**
   * The turn's timeline, in the order it happened.
   *
   * Null on a user turn, on a turn of a single part, and on any assistant turn
   * written before the backend recorded this - which is what
   * `buildAssistantParts` is still here for.
   */
  parts?: RawMessagePart[] | null;
  /** Who wrote each `steer` entry of `parts`, in their order. */
  steered_by?: RawSteerSender[] | null;
  user_rating?: number | null;
  rating_count?: { likes: number; dislikes: number } | null;
  reactions?: ReactionGroup[] | null;
  files?: ChatMessageFile[] | null;
  sender?: ChatPerson | null;
  sender_gone?: boolean;
  author?: RawMessageAuthor | null;
  reply_to?: WireReply | null;
  /** What the turn cost. Absent on a message written before it was recorded. */
  input_tokens?: number | null;
  output_tokens?: number | null;
  cost_usd?: string | null;
  /** A spoken turn's id within its voice call; null for a typed turn. */
  turn_id?: string | null;
  /** Whether the caller talked over this spoken answer. */
  interrupted?: boolean;
}

/**
 * Replay a stored timeline exactly as it happened.
 *
 * This is the path that makes a reopened conversation the one somebody watched:
 * the backend records the order it streamed (`MessagePart`), so there is nothing
 * to infer. A turn that wrote an introduction, drew three charts and then
 * summarised them comes back in that order, with both blocks of text.
 *
 * A `tool` entry names a call in `tool_calls` rather than repeating it. One
 * naming a call that is not there is dropped: the two are written in the same
 * transaction, so it means a call was deleted from under the timeline, and half
 * a step is worse than a missing one.
 */
export function replayStoredParts(
  stored: RawMessagePart[],
  toolCalls: ToolCall[],
  msgId: string,
  steeredBy: RawSteerSender[] = [],
): MessagePart[] {
  const byId = new Map(toolCalls.map((tc) => [tc.id, tc]));
  const steers = stored.filter((entry) => entry.type === "steer");
  const parts: MessagePart[] = [];
  stored.forEach((entry, index) => {
    if (entry.type === "tool") {
      const toolCall = entry.tool_call_id ? byId.get(entry.tool_call_id) : undefined;
      if (toolCall) parts.push({ id: toolCall.id, type: "tool" as const, toolCall });
      return;
    }
    if (entry.type === "ask_user") {
      parts.push({
        id: `${msgId}-ask_user-${index}`,
        type: "ask_user" as const,
        question: entry.question ?? "",
        answer: entry.answer ?? "",
        ...(entry.asked_by ? { askedBy: entry.asked_by } : {}),
      });
      return;
    }
    if (entry.type === "model_setup") {
      parts.push({
        id: `${msgId}-setup-${index}`,
        type: "model_setup",
        content: entry.text ?? "",
        setupAgentId: entry.setup_agent_id ?? undefined,
      });
      return;
    }
    if (entry.type === "phone_call") {
      if (entry.phone_call_id)
        parts.push({
          id: `${msgId}-phone-${index}`,
          type: "phone_call",
          phoneCallId: entry.phone_call_id,
        });
      return;
    }
    if (entry.type === "workflow_run") {
      parts.push({
        id: `${msgId}-workflow_run-${index}`,
        type: "workflow_run" as const,
        workflowRun: {
          workflowId: entry.workflow_id ?? "",
          workflowName: entry.workflow_name ?? null,
          runId: entry.run_id ?? null,
          status: entry.status ?? "succeeded",
          error: entry.error ?? null,
        },
      });
      return;
    }
    // A user turn's mention is its own chip, never a block of the timeline.
    if (!entry.text || entry.type === "mention" || entry.type === "room_event") return;
    // Indexed, because a turn has more than one block of each kind - that is the
    // whole point of storing the order - and `${msgId}-text` twice is one React
    // key for two rows.
    parts.push({
      id: `${msgId}-${entry.type}-${index}`,
      type: entry.type,
      content: entry.text,
      ...(entry.type === "steer" && {
        steeredBy: steerSenderFromWire(steeredBy[steers.indexOf(entry)]),
      }),
    });
  });
  return parts;
}

/**
 * Rebuild a plausible timeline for a turn whose real one was never recorded.
 *
 * The fallback, not the path: assistant turns written before the backend stored
 * `parts` have flat fields and no interleaving, so the best available guess is
 * reasoning, then the tools, then the answer. It is wrong for any turn that
 * spoke between its tool calls, and that cannot be fixed here - the text was
 * never saved. `replayStoredParts` is what runs for anything written since.
 */
export function buildAssistantParts(
  toolCalls: ToolCall[],
  content: string,
  msgId: string,
  thinking?: string | null,
): MessagePart[] {
  const parts: MessagePart[] = [];
  if (thinking) {
    parts.push({ id: `${msgId}-thinking`, type: "thinking" as const, content: thinking });
  }
  for (const tc of toolCalls) {
    parts.push({ id: tc.id, type: "tool" as const, toolCall: tc });
  }
  if (content) parts.push({ id: `${msgId}-text`, type: "text" as const, content });
  return parts;
}

/**
 * What a stored tool call's status means once the conversation is being read back.
 *
 * `failed` is this repository's word for the state the chat calls `error`.
 *
 * Only an explicitly live run can still finish a running step. A missing
 * result on a historical row does not establish that the call was stopped.
 *
 * A stored *awaiting_approval* passes through unchanged, and must (#601): the run
 * parked on that call and a person can still decide it, so it is a present-tense
 * state rather than an unwritten outcome. It does not outlive the run either way -
 * a resume settles the row with what the call returned, an expiry settles it with
 * the timeout notice.
 */
function replayedStatus(stored: string, runStatus: RawMessage["run_status"]): ToolCall["status"] {
  if (stored === "failed") return "error";
  if (stored === "running" || stored === "pending")
    return runStatus === "running" ? stored : "unfinished";
  return stored as ToolCall["status"];
}

function accountFromWire(author: RawMessageAuthor | null | undefined): ChannelAccount | undefined {
  return author
    ? {
        platform: author.platform,
        name: author.display_name || (author.username ? `@${author.username}` : undefined),
        userId: author.user_id ?? undefined,
      }
    : undefined;
}

function steerSenderFromWire(by: RawSteerSender | undefined): SteerSender | undefined {
  return (
    by && { sender: by.sender, sender_gone: by.sender_gone, account: accountFromWire(by.author) }
  );
}

export function conversationMessageToChatMessage(msg: RawMessage): ChatMessage {
  const toolCalls: ToolCall[] | undefined = msg.tool_calls?.map((tc) => ({
    id: tc.tool_call_id,
    name: tc.tool_name,
    tool_id: tc.tool_id,
    presentation_kind: tc.presentation_kind,
    ui_visibility: tc.ui_visibility ?? null,
    args: tc.args,
    result: tc.result,
    status: replayedStatus(tc.status, msg.run_status),
    mcp_app: tc.mcp_app ?? null,
    approval_id: tc.approval_id ?? null,
    decided_via: tc.decided_via ?? null,
    plan_approval_id: tc.plan_approval_id ?? null,
  }));

  const parts: MessagePart[] | undefined =
    msg.role !== "assistant"
      ? undefined
      : msg.parts && msg.parts.length > 0
        ? replayStoredParts(msg.parts, toolCalls ?? [], msg.id, msg.steered_by ?? [])
        : buildAssistantParts(toolCalls ?? [], msg.content, msg.id, msg.thinking);

  const files = Array.isArray(msg.files) ? msg.files : undefined;
  const mentions = (msg.parts ?? []).flatMap((part): Mentionable[] =>
    part.type === "mention" && part.mention_kind && part.mention_id
      ? [{ kind: part.mention_kind, id: part.mention_id, name: part.text ?? part.mention_id }]
      : [],
  );

  const said = msg.parts?.find((part) => part.type === "room_event")?.status;
  const event = said === "joined" || said === "left" ? said : undefined;

  return {
    id: msg.id,
    clientMessageId: msg.client_message_id ?? undefined,
    ...(msg.room_removed && { roomRemoved: true }),
    ...(event && { roomEvent: event }),
    role: msg.role,
    content: msg.content,
    thinking: msg.thinking ?? undefined,
    timestamp: new Date(msg.created_at),
    conversationId: msg.conversation_id,
    fileSource: msg.parts?.find((part) => part.file_source != null)?.file_source ?? undefined,
    sender: msg.sender ?? undefined,
    senderGone: msg.sender_gone === true || undefined,
    account: accountFromWire(msg.author),
    replyTo: replyFromWire(msg.reply_to),
    agentId: msg.agent_id ?? undefined,
    agentVersion: msg.agent_version ?? undefined,
    runId: msg.run_id ?? undefined,
    runFinished: [
      "completed",
      "failed",
      "cancelled",
      "guardrail_blocked",
      "budget_exceeded",
      "loop_stopped",
    ].includes(msg.run_status ?? ""),
    runLive: (msg.role === "user" && msg.run_status === "running") || undefined,
    runStartedAt: msg.run_started_at ? new Date(msg.run_started_at) : undefined,
    runWaitingFor:
      msg.run_status === "awaiting_approval"
        ? "approval"
        : msg.run_status === "awaiting_answer"
          ? "answer"
          : undefined,
    // Only the one worth drawing. A completed run needs no marker, and a run
    // still going has no answer on screen to mark.
    wasStopped: msg.run_status === "cancelled",
    runFailed: isProblem(msg.run_status),
    runOverBudget: msg.run_status === "budget_exceeded" || undefined,
    runStepNames: msg.run_step_names?.length ? msg.run_step_names : undefined,
    runError: msg.run_status === "failed" ? (msg.run_error ?? undefined) : undefined,
    runWaitingReason:
      msg.run_status === "awaiting_approval" ? (msg.run_waiting_reason ?? undefined) : undefined,
    turnId: msg.turn_id ?? undefined,
    interrupted: msg.interrupted === true || undefined,
    runDurationMs: msg.run_duration_ms ?? undefined,
    usage: storedUsage(msg) ?? undefined,
    toolCalls,
    parts:
      parts && msg.run_status === "completed" && !msg.interrupted
        ? settleText(parts, msg.content, "completed", msg.id)
        : parts,
    user_rating: msg.user_rating ?? undefined,
    rating_count: msg.rating_count ?? undefined,
    reactions: msg.reactions?.length ? msg.reactions : undefined,
    files,
    fileIds: files?.map((f) => f.id),
    mentions: mentions.length > 0 ? mentions : undefined,
  };
}

export function conversationMessagesToChatMessages(msgs: RawMessage[]): ChatMessage[] {
  return msgs.map(conversationMessageToChatMessage);
}

/** The message a turn answers, as the API and the live turn frame both send it. */
export interface WireReply {
  message_id: string;
  role: ChatMessage["role"];
  excerpt: string;
  sender?: ChatPerson | null;
  author?: RawMessageAuthor | null;
  agent_id?: string | null;
  passage?: boolean;
  quoted?: WireReply | null;
}

/** The quote a turn carries, or nothing for a turn that answers no message. */
export function replyFromWire(reply: WireReply | null | undefined): MessageReply | undefined {
  return reply
    ? {
        messageId: reply.message_id,
        role: reply.role,
        excerpt: reply.excerpt,
        ...(reply.passage ? { passage: true } : {}),
        sender: reply.sender ?? undefined,
        account: accountFromWire(reply.author),
        agentId: reply.agent_id ?? undefined,
        quoted: replyFromWire(reply.quoted),
      }
    : undefined;
}
