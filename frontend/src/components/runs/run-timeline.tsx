"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { toolLookupName } from "@/lib/tool-identity";

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ChevronRight, Paperclip, ThumbsDown } from "lucide-react";

import { ReactionChips } from "@/components/chat/reaction-chips";
import { CopyButton } from "@/components/chat/copy-button";
import { TableCallReadout } from "@/components/chat/tool-results/table-call";
import { MarkdownContent } from "@/components/chat/markdown-content";
import { MessageCost } from "@/components/chat/message-cost";
import { useSteerAuthor } from "@/components/chat/use-steer-author";
import { surfaceLabel } from "@/components/runs/surface-icon";
import { AddToDatasetButton } from "@/components/datasets/add-to-dataset-button";
import { FileCard, FileViewer } from "@/components/files";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/states";
import { useRunTranscript } from "@/hooks";
import { toolDisplayName } from "@/lib/agent-step-captions";
import { conversationMessageToChatMessage } from "@/lib/conversation-to-chat";
import { getRunFileUrl, runAttachmentAccess } from "@/lib/file-api";
import { isRenderSafeImage, suffixOf } from "@/lib/file-kinds";
import { glideOrJump } from "@/lib/motion";
import { cn, formatDateTime } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { ChatMessage, ChatMessageFile, SteerSender, ToolCall } from "@/types";
import type { RunTranscriptMessage } from "@/types/runs";
import { StandaloneRunTimeline } from "./standalone-run-timeline";

/**
 * The whole conversation the run sits in, scrolled to the run - the trace the
 * detail view is for.
 *
 * The thread, not only the run's own turns, because a run is an answer to
 * something: what the agent was asked three turns earlier is usually the
 * explanation for what it did here. The turns this run wrote are marked and the
 * first of them is scrolled into view, so the reader lands on the run and can
 * scroll up for the context.
 *
 * **A turn is rendered from the stored row whole**, not from a hand-copied
 * subset of it. `conversationMessageToChatMessage` has always mapped the files
 * and the per-turn cost; this surface used to rebuild its argument field by
 * field and dropped both on the way, so a question with a document attached to
 * it rendered as a question with nothing attached to it - on the one page whose
 * job is to say what actually reached the model.
 *
 * Tool calls render *raw* - the name, the stored status, the input as JSON, the
 * output as it was recorded - deliberately not through the chat's renderers.
 * This is the operator's view: the question here is "what exactly went over the
 * wire", and a chart drawn pretty is an answer to a different question the chat
 * already gives. The *order* of a turn's parts is still the chat's own replay,
 * so the two surfaces cannot disagree about what happened when.
 *
 * A run with no conversation behind it - an API call, a resumed run - has no
 * transcript by construction, and says so rather than drawing an empty page
 * that reads as "the run did nothing".
 */
export function RunTimeline({ runId }: { runId: string }) {
  const t = useTranslations("pages.runs");
  const ts = useTranslations("states");
  const locale = useLocale();
  const { transcript, isLoading, error } = useRunTranscript(runId, "conversation");

  if (isLoading)
    return (
      <ol className="space-y-4" role="status" aria-label={ts("loading")}>
        {[0, 1, 2].map((turn) => (
          <li key={turn} className="border-border space-y-2 border-l-2 pl-4" aria-hidden>
            <Skeleton className="h-4 w-48" />
            <Skeleton className="h-16 w-full" />
          </li>
        ))}
      </ol>
    );
  if (error || transcript === undefined) {
    return <ErrorState title={t("transcriptCouldNotBeRead")} />;
  }
  if (transcript.conversation_id === null) {
    return <StandaloneRunTimeline runId={transcript.run_id} />;
  }

  // The anchor is the answer's own, not the id asked for. Stepping through a
  // thread holds the previous transcript while the next is in flight, and the
  // two are the same turns - so marking them against the run being *requested*
  // would blank the marks for as long as the request took, on a list that was
  // already right. `run_id` moves when the answer does, which is what makes the
  // step read as the anchor gliding rather than the page reloading.
  const anchorRunId = transcript.run_id;
  const groups = groupByRun(transcript.items);

  return (
    <ol className="space-y-2">
      {groups.map((group, index) => (
        <TimelineGroup
          key={group.key}
          group={group}
          transcriptItems={transcript.items}
          runId={runId}
          anchored={group.runId === anchorRunId}
          position={index + 1}
          locale={locale}
        />
      ))}
    </ol>
  );
}

/** Consecutive turns of one run, in the order the thread holds them. */
interface RunGroup {
  key: string;
  runId: string | null;
  items: RunTranscriptMessage[];
}

/**
 * The thread cut into runs.
 *
 * By *consecutive* run id rather than by grouping every turn of a run together,
 * because the thread's order is the fact being shown: two runs interleave only
 * if that is what happened, and a grouping that reordered turns would invent a
 * conversation nobody had. A turn no run wrote - a message somebody appended by
 * hand - carries a null id and groups with its neighbours that also have one.
 */
function groupByRun(items: RunTranscriptMessage[]): RunGroup[] {
  const groups: RunGroup[] = [];
  for (const item of items) {
    const runId = item.run_id ?? null;
    const current = groups.at(-1);
    if (current !== undefined && current.runId === runId) current.items.push(item);
    else groups.push({ key: item.id, runId, items: [item] });
  }
  return groups;
}

/**
 * One run's turns, folded unless it is the one being read.
 *
 * The thread is the context a run is judged against - what the agent was asked
 * three turns earlier usually explains what it did here - but read as one flat
 * list it is worse than no context at all: every turn looks equally relevant,
 * and the answer somebody opened the page for is somewhere in the middle of
 * fifteen others. So each run is a section, and only the one being read opens.
 *
 * The header says what the section is before it is opened: how many turns, when,
 * and - for the run being read - that it is this one. Opening one is local
 * state, so a reader who wants two runs side by side gets them.
 */
function TimelineGroup({
  group,
  transcriptItems,
  runId,
  anchored,
  position,
  locale,
}: {
  group: RunGroup;
  transcriptItems: RunTranscriptMessage[];
  /** The run being read, which is how a turn's attachments are addressed. */
  runId: string;
  /** Written by the run the panel is showing - the one that opens. */
  anchored: boolean;
  /** Which section of the thread this is, for a header that can say so. */
  position: number;
  locale: string;
}) {
  const t = useTranslations("pages.runs");
  const [open, setOpen] = useState(anchored);
  const ref = useRef<HTMLLIElement>(null);

  // Opened by the step that made this section the anchor, adjusted during
  // render rather than from an effect - the idiom `RunHistoryTab` uses for the
  // same shape. It stays a *starting* state: a reader who folds the run they
  // are reading keeps it folded until they step somewhere else.
  const [wasAnchored, setWasAnchored] = useState(anchored);
  if (wasAnchored !== anchored) {
    setWasAnchored(anchored);
    if (anchored) setOpen(true);
  }

  // Land the reader on the run rather than at the top of a thread that may be
  // long, and glide rather than jump: this fires again on every step through the
  // thread, where the sections do not otherwise change.
  useEffect(() => {
    const section = ref.current;
    const scrollport = section?.closest<HTMLElement>("[data-run-scrollport]");
    if (!anchored || !section || !scrollport) return;
    // scrollIntoView also scrolls the page around this panel. Its smooth glide
    // moved the header (and Close) while the reader was trying to click it.
    scrollport.scrollTo?.({
      top:
        scrollport.scrollTop +
        section.getBoundingClientRect().top -
        scrollport.getBoundingClientRect().top,
      behavior: glideOrJump(),
    });
  }, [anchored]);

  const first = group.items[0];
  const stamp = first?.created_at;

  return (
    <li ref={ref}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
        className="hover:bg-muted/40 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs transition-colors"
      >
        <ChevronRight
          className={cn("h-3.5 w-3.5 shrink-0 transition-transform", open && "rotate-90")}
          aria-hidden
        />
        <span className={cn("font-medium", anchored ? "text-primary" : "text-foreground")}>
          {anchored ? t("thisRun") : t("earlierInThread", { position })}
        </span>
        <span className="text-muted-foreground">
          {t("turnsInRun", { count: group.items.length })}
        </span>
        {stamp !== undefined && (
          <span className="text-muted-foreground ml-auto">{formatDateTime(stamp, locale)}</span>
        )}
      </button>
      {open && (
        <ol className="space-y-4 px-1 pt-3">
          {group.items.map((item) => (
            <TimelineTurn
              key={item.id}
              item={item}
              runId={runId}
              ownTurn={anchored}
              locale={locale}
              reply={replyEndingAt(transcriptItems, transcriptItems.indexOf(item))}
            />
          ))}
        </ol>
      )}
    </li>
  );
}

/**
 * The agent's reply that `items[index]` ends - the steps it wrote in a row, a
 * tool call's and the answer's alike - with whether anybody rated one of them
 * down, or `null` when the reply goes on past it.
 */
function replyEndingAt(
  items: RunTranscriptMessage[],
  index: number,
): { ratedDown: boolean; asked?: { question: string; earlier: boolean }; answer: string } | null {
  if (items[index]!.role !== "assistant" || items[index + 1]?.role === "assistant") return null;
  let start = index;
  while (start > 0 && items[start - 1]!.role === "assistant") start -= 1;
  const steps = items.slice(start, index + 1);
  const questionIndex = items.slice(0, start).findLastIndex((step) => step.role === "user");
  const question = items[questionIndex];
  return {
    ratedDown: steps.some((step) => (step.rating_count?.dislikes ?? 0) > 0),
    asked:
      question === undefined
        ? undefined
        : { question: question.content, earlier: questionIndex > 0 },
    answer: steps
      .map((step) => step.content.trim())
      .filter(Boolean)
      .join("\n\n"),
  };
}

function TimelineTurn({
  item,
  runId,
  ownTurn,
  locale,
  reply,
}: {
  item: RunTranscriptMessage;
  /**
   * The run being read, which is how an attachment is addressed.
   *
   * Not the run that wrote the turn: the timeline shows the whole thread, and a
   * file is authorised through the conversation the run sits in - the same reach
   * the transcript itself was granted.
   */
  runId: string;
  /** Written by the focused run - marked, where the rest of the thread is context. */
  ownTurn: boolean;
  locale: string;
  /** The agent's reply this turn ends, which is added to a dataset as one case. */
  reply: ReturnType<typeof replyEndingAt>;
}) {
  const t = useTranslations("pages.runs");

  // The stored row, handed over whole. `RunTranscriptMessage` is declared
  // structurally compatible with the conversation reader's `RawMessage` for
  // exactly this, so the parts, the files and the cost all come back from one
  // mapping rather than from a list of fields somebody has to remember to grow.
  const message: ChatMessage = conversationMessageToChatMessage({
    ...item,
    conversation_id: "",
    role: item.role as "user" | "assistant" | "system",
    created_at: item.created_at ?? "",
  });
  const dislikes = item.rating_count?.dislikes ?? 0;

  return (
    <li
      className={cn(
        "relative border-l-2 pl-4",
        ownTurn ? "border-primary" : "border-border opacity-70",
      )}
    >
      <div className="text-muted-foreground mb-1 flex flex-wrap items-center gap-2 text-xs">
        {item.role === "user" ? (
          <Asker item={item} />
        ) : (
          <span className="text-foreground font-medium">
            {t(item.role === "assistant" ? "turnAgent" : "turnSystem")}
          </span>
        )}
        {item.created_at && <span>{formatDateTime(item.created_at, locale)}</span>}
        {/* Which model wrote this turn, on the turn. A thread can be switched
            between models mid-conversation, so the run header's one label is
            the last answer's rather than every answer's. */}
        {item.model_name != null && (
          <span className="min-w-0 font-mono break-all">{item.model_name}</span>
        )}
        {message.usage && <MessageCost usage={message.usage} />}
        {item.context_used_tokens != null && (
          <span className="font-mono" title={t("contextCarriedHint")}>
            {t("contextCarried", { tokens: item.context_used_tokens })}
          </span>
        )}
        {dislikes > 0 && (
          <span className="text-destructive-ink inline-flex items-center gap-1">
            <ThumbsDown className="h-3 w-3" aria-hidden />
            {t("ratedDownCount", { count: dislikes })}
          </span>
        )}
      </div>

      {item.role === "user" ? (
        // The person's own words, kept verbatim: what they typed is evidence,
        // and rendering their markdown would change the thing being recorded.
        // It still gets a copy button, because a prompt is the most reached-for
        // text on this page - it is what somebody pastes into chat to try again.
        <CopyablePanel text={item.content}>
          <div className="text-sm whitespace-pre-wrap">{item.content}</div>
        </CopyablePanel>
      ) : (
        <div className="space-y-2">
          {(message.parts ?? []).map((part) =>
            part.type === "tool" && part.toolCall !== undefined ? (
              <RawToolCall key={part.id} toolCall={part.toolCall} />
            ) : part.type === "thinking" ? (
              <NativeDisclosure key={part.id} className="text-muted-foreground text-sm">
                <summary className="cursor-pointer select-none">{t("reasoning")}</summary>
                {/* The model's own reasoning is markdown too - it writes lists
                    and headings in here exactly as it does in an answer. */}
                <div className="mt-1">
                  <MarkdownContent content={part.content ?? ""} inertImages />
                </div>
              </NativeDisclosure>
            ) : part.type === "ask_user" ? (
              <div
                key={part.id}
                className="border-foreground/10 text-muted-foreground space-y-1 border-l pl-3 text-sm"
              >
                <div className="font-medium">
                  {part.askedBy ? t("askedUserBy", { name: part.askedBy }) : t("askedUser")}
                </div>
                <div className="text-foreground/80 whitespace-pre-wrap">{part.question}</div>
                <div className="font-medium">{t("answered")}</div>
                <div className="text-foreground/80 whitespace-pre-wrap">{part.answer}</div>
              </div>
            ) : part.type === "steer" ? (
              <Addition key={part.id} text={part.content ?? ""} by={part.steeredBy} />
            ) : (
              // Rendered, not printed. This is the same text the chat shows
              // through `MarkdownContent`, and it was coming out here as raw
              // source - `## Poland`, `**Official name:**`, tables as pipes -
              // so the one page built for reading back what an agent said was
              // the one place it was unreadable.
              <CopyablePanel key={part.id} text={part.content ?? ""} bare>
                <div className="text-sm">
                  <MarkdownContent content={part.content ?? ""} inertImages />
                </div>
              </CopyablePanel>
            ),
          )}
        </div>
      )}

      {message.files && message.files.length > 0 && (
        <TurnAttachments runId={runId} files={message.files} />
      )}

      {/* What the people in the chat said with emoji, read-only here: a
          reaction is not a rating, but it is what they made of the answer. */}
      <ReactionChips groups={message.reactions ?? []} onToggle={null} className="mt-2" />

      {/* The words somebody left with a thumb down - the complaint, beside the
          answer it judged. */}
      {item.rating_comment && (
        <blockquote className="text-muted-foreground border-destructive-ink/40 mt-2 border-l-2 pl-3 text-sm italic">
          {item.rating_comment}
        </blockquote>
      )}
      {reply !== null && (
        <div className="mt-3">
          <AddToDatasetButton
            messageId={item.id}
            ratedDown={reply.ratedDown}
            asked={reply.asked}
            answer={reply.answer}
          />
        </div>
      )}
    </li>
  );
}

/** What somebody sent into the run while it worked, under their name: not the agent's words. */
function Addition({ text, by }: { text: string; by?: SteerSender }) {
  const { name, unverified } = useSteerAuthor(by);
  return (
    <div className="border-foreground/10 space-y-1 border-l pl-3">
      <div className="flex min-w-0 items-center gap-1.5 text-xs">
        <span className="text-foreground min-w-0 font-medium break-words">{name}</span>
        {unverified && (
          <Badge variant="outline" className="shrink-0">
            {unverified}
          </Badge>
        )}
      </div>
      <CopyablePanel text={text}>
        <div className="text-sm whitespace-pre-wrap">{text}</div>
      </CopyablePanel>
    </div>
  );
}

/** Who asked this question, as the run list's "Asked by" names them. */
function Asker({ item }: { item: RunTranscriptMessage }) {
  const t = useTranslations("pages.runs");
  const tRail = useTranslations("chat.rail");
  const meId = useAuthStore((state) => state.user?.id ?? null);
  const account = item.sender ? null : item.asked_in_chat;

  let name = t("inputPrompt");
  if (item.sender) name = item.sender.user_id === meId ? t("turnUser") : item.sender.name;
  else if (account) name = account.name;
  else if (item.asked_by_visitor) name = t("anonymousRequester");
  else if (item.sender_gone) name = tRail("formerMember");

  return (
    <span
      className="flex min-w-0 items-center gap-1.5"
      title={
        account
          ? t(account.bot_name ? "askedInChatThrough" : "askedInChat", {
              platform: surfaceLabel(account.platform, t),
              name: account.name,
              hasHandle: account.handle ? "yes" : "no",
              handle: account.handle ?? "",
              bot: account.bot_name ?? "",
            })
          : undefined
      }
    >
      <span className="text-foreground min-w-0 font-medium break-words">{name}</span>
      {account && (
        <Badge variant="outline" className="shrink-0">
          {t("unverifiedSender")}
        </Badge>
      )}
    </span>
  );
}

/**
 * What arrived with the turn, openable.
 *
 * Openable and not only named, because "the agent answered badly" and "the
 * agent was handed a scan with no text layer in it" are the same transcript
 * until somebody can look at the file. The card and the viewer are the ones
 * every other surface uses, so a document means the same thing here as it does
 * in the chat it was uploaded to.
 */
function TurnAttachments({ runId, files }: { runId: string; files: ChatMessageFile[] }) {
  const t = useTranslations("pages.runs");
  const [opened, setOpened] = useState<ChatMessageFile | null>(null);
  return (
    <div className="mt-2 space-y-2">
      <p className="text-muted-foreground inline-flex items-center gap-1 text-xs tracking-wide uppercase">
        <Paperclip className="h-3 w-3" aria-hidden />
        {t("attachedFiles", { count: files.length })}
      </p>
      <div className="flex flex-wrap gap-2">
        {files.map((file) => (
          <FileCard
            key={file.id}
            name={file.filename}
            mimeType={file.mime_type}
            imageUrl={isRenderSafeImage(file.mime_type) ? getRunFileUrl(runId, file.id) : null}
            typeLabel={suffixOf(file.filename).toUpperCase() || file.file_type.toUpperCase()}
            onOpen={() => setOpened(file)}
          />
        ))}
      </div>
      {opened !== null && (
        <FileViewer
          file={{ name: opened.filename, mimeType: opened.mime_type }}
          access={runAttachmentAccess(runId, { id: opened.id, filename: opened.filename })}
          onClose={() => setOpened(null)}
        />
      )}
    </div>
  );
}

/**
 * One tool call, as it went over the wire: the input JSON and the recorded
 * output, under the tool's registered name and stored status. Deliberately no
 * pretty renderer - that is the chat's answer to a different question.
 *
 * Both blocks are copyable, because the next thing somebody does with a tool
 * input that produced a wrong answer is paste it somewhere and run it again.
 */
/**
 * A block of transcript with a copy button in its corner.
 *
 * Reading a run back is half the job; the other half is *taking* something out
 * of it - the prompt to try again, an answer to paste into a ticket, the error
 * to search for. None of that was reachable without selecting text by hand
 * across a scrolling panel.
 *
 * The button is revealed on hover and on focus, and it is `absolute` so it
 * costs the text no width. `bare` is for a block that already sits in the
 * timeline's own flow and needs no second surface around it.
 */
function CopyablePanel({
  text,
  children,
  bare = false,
}: {
  text: string;
  children: ReactNode;
  bare?: boolean;
}) {
  if (!text) return <>{children}</>;
  return (
    <div className={cn("group/copy relative", !bare && "bg-muted/40 rounded-md p-3")}>
      {children}
      {/* The wrapper owns the reveal, so the button is told to stop hiding
          itself. `CopyButton` carries its own `opacity-0 group-hover:…`, which
          listens for an *unnamed* `.group` ancestor - this one is `group/copy`,
          so the button's own rule never fired and the control stayed invisible
          at every state. `opacity-100` here wins because `cn` merges it last.

          `touch:` because a device that cannot hover raises no
          `focus-visible` on a tap either: without it there is nothing to
          reveal the control and nothing to tell somebody where to tap. */}
      <div className="touch:opacity-100 absolute top-1 right-1 opacity-0 transition-opacity group-hover/copy:opacity-100 focus-within:opacity-100">
        <CopyButton text={text} className="opacity-100" />
      </div>
    </div>
  );
}

function RawToolCall({ toolCall }: { toolCall: ToolCall }) {
  const t = useTranslations("pages.runs");
  const tTools = useTranslations("chat.tools");
  // A closed <details> keeps its children mounted, so the table readout - which
  // reads the table - waits for the step to be opened.
  const [open, setOpen] = useState(false);
  const args = JSON.stringify(toolCall.args, null, 2);
  const result =
    typeof toolCall.result === "string"
      ? toolCall.result
      : JSON.stringify(toolCall.result, null, 2);
  return (
    <NativeDisclosure
      className="group/tool bg-muted/40 rounded-lg"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      {/* What the step did in words, with the tool's own id beside it for the
          reader matching it against a trace - and how it ended as a dot and a
          word rather than the raw state name. */}
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-2 text-xs select-none">
        <span className="text-foreground font-medium">
          {toolDisplayName(toolLookupName(toolCall) || toolCall.name, tTools)}
        </span>
        <span className="text-muted-foreground truncate font-mono">{toolCall.name}</span>
        <span className="text-muted-foreground ml-auto flex shrink-0 items-center gap-2">
          <span
            aria-hidden
            className={cn(
              "h-1.5 w-1.5 rounded-full",
              toolCall.status === "completed"
                ? "bg-success"
                : toolCall.status === "error"
                  ? "bg-destructive"
                  : "bg-muted-foreground/50",
            )}
          />
          {t("toolState", { status: toolCall.status })}
        </span>
      </summary>
      <div className="space-y-2 px-3 pt-1 pb-3">
        {/* A table call in the table's labels; the raw input and output stay below it. */}
        {open && (
          <TableCallReadout
            toolName={toolLookupName(toolCall)}
            args={toolCall.args}
            result={toolCall.result}
          />
        )}
        <div className="group flex items-center justify-between gap-2">
          <p className="text-muted-foreground text-xs tracking-wide uppercase">{t("toolInput")}</p>
          <CopyButton text={args} />
        </div>
        <pre className="bg-muted/40 overflow-x-auto rounded p-2 text-xs">{args}</pre>
        {toolCall.result != null && (
          <>
            <div className="group flex items-center justify-between gap-2">
              <p className="text-muted-foreground text-xs tracking-wide uppercase">
                {t("toolOutput")}
              </p>
              <CopyButton text={result} />
            </div>
            <pre className="bg-muted/40 overflow-x-auto rounded p-2 text-xs whitespace-pre-wrap">
              {result}
            </pre>
          </>
        )}
      </div>
    </NativeDisclosure>
  );
}
