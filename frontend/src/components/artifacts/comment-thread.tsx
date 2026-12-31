"use client";

import { useQuery } from "@tanstack/react-query";
import { Bot, Check, X } from "lucide-react";
import Link from "next/link";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { z } from "zod";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, EntityAvatar, IconButton, Input, Spinner } from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { apiClient } from "@/lib/api-client";
import { SessionChangedError } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { getRunRequest } from "@/lib/tables-api";
import { cn, timeAgo } from "@/lib/utils";
import { useAuthStore, useOrgStore } from "@/stores";
import type { AgentRun, RunTranscript } from "@/types/runs";
import {
  useAppDiscussion,
  useDiscussionActions,
  type Comment,
  type DiscussionDraft,
  type Note,
} from "./app-discussion";

/** The longest comment; `CommentCreate.body` in the service's schema. */
export const MAX_COMMENT = 8000;

const suggestion = z.object({ before: z.string().min(1).max(8000), after: z.string().max(8000) });
type Suggestion = z.infer<typeof suggestion>;

/** Only an exact, unique part of the selected text is a candidate for replacement. */
export function parseSuggestions(output: string, quote: string): Suggestion[] {
  let value: unknown;
  try {
    value = JSON.parse(
      output
        .trim()
        .replace(/^\x60{3}(?:json)?\s*/i, "")
        .replace(/\s*\x60{3}$/, ""),
    );
  } catch (error) {
    if (error instanceof SyntaxError) return [];
    throw error;
  }
  const parsed = z.array(suggestion).max(24).safeParse(value);
  if (!parsed.success) return [];
  const ranges: { start: number; end: number }[] = [];
  return parsed.data.filter(({ before, after }) => {
    const start = quote.indexOf(before),
      end = start + before.length;
    if (
      start < 0 ||
      start !== quote.lastIndexOf(before) ||
      before === after ||
      ranges.some((r) => start < r.end && end > r.start)
    )
      return false;
    ranges.push({ start, end });
    return true;
  });
}

function AgentChanges({
  requestId,
  note,
  post,
  use,
  all,
  busy,
}: {
  requestId: string;
  note: Comment;
  post: (note: Note) => void;
  /** Puts the fix into the working copy; absent for whoever may not change it. */
  use?: (note: Note) => void;
  all: Comment[];
  busy: boolean;
}) {
  const t = useTranslations("appWorkspace");
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const query = useQuery({
    queryKey: qk.artifacts.proposals(requestId, org, generation),
    queryFn: () => getRunRequest(requestId),
    gcTime: 0,
    retry: false,
    refetchInterval: ({ state }) =>
      state.status === "error" || (state.data && !["queued", "running"].includes(state.data.status))
        ? false
        : 1800,
  });
  const agents = useTranslations("agents");
  const run = query.data;
  const result = run?.result;
  // The job finishes when a tool pauses. Only the live run can report a later decision.
  const resumeId =
    result && ["awaiting_approval", "awaiting_answer"].includes(result.status)
      ? result.run_id
      : null;
  const resumed = useQuery({
    queryKey: qk.artifacts.resumedProposal(requestId, org, generation, resumeId),
    enabled: !!resumeId,
    retry: false,
    gcTime: 0,
    queryFn: async () => {
      const path = "/runs/" + encodeURIComponent(resumeId ?? "");
      const options = { organizationId: org };
      const current = await apiClient.get<AgentRun>(path, options);
      if (current.status !== "completed") return { status: current.status, output: "" };
      if (
        generation !== useAuthStore.getState().sessionGeneration ||
        org !== useOrgStore.getState().activeOrgId
      )
        throw new SessionChangedError();
      const transcript = await apiClient.get<RunTranscript>(path + "/transcript", options);
      const answer = transcript.items.findLast(
        (item) => item.role === "assistant" && item.run_id === resumeId && item.content.trim(),
      );
      return { status: current.status, output: answer?.content ?? "" };
    },
    refetchInterval: ({ state }) =>
      state.status !== "error" &&
      state.data &&
      ["running", "awaiting_approval", "awaiting_answer"].includes(state.data.status)
        ? 2500
        : false,
  });
  const latest = resumeId ? (resumed.data ?? result) : result;
  if (query.isError || resumed.isError) {
    const retry = query.isError ? query.refetch : resumed.refetch;
    return (
      <Button variant="ghost" size="sm" onClick={() => void retry()}>
        {t("retry")}
      </Button>
    );
  }
  if (!run || run.status === "queued" || run.status === "running" || latest?.status === "running")
    return (
      <div className="text-muted-foreground flex items-center gap-2 text-xs" role="status">
        <Spinner />
        {t("agentWorking")}
      </div>
    );
  if (latest?.status === "awaiting_approval" || latest?.status === "awaiting_answer")
    return (
      <Link
        className="text-sm underline"
        href={ROUTES.CHAT + "?id=" + encodeURIComponent(run.conversation_id)}
      >
        {agents(
          latest.status === "awaiting_approval" ? "runAwaitingApproval" : "runAwaitingAnswer",
        )}
      </Link>
    );
  const edits =
    run.status === "completed" && latest?.status === "completed"
      ? parseSuggestions(latest.output, note.quote)
      : [];
  if (!edits.length)
    return (
      <p role="status" className="text-muted-foreground text-xs">
        {t("requestFailed")}
      </p>
    );
  return edits.map(({ before, after }) => {
    const shared = all.some(
      (c) => c.quote === before && c.replacement === after && c.author_id === note.author_id,
    );
    return (
      <div key={before} className="space-y-2">
        <Change before={before} after={after} />
        {shared ? (
          <Check className="size-4" aria-label={t("saved")} />
        ) : (
          <Button
            size="sm"
            variant={use ? "default" : "outline"}
            disabled={busy}
            onClick={() =>
              (use ?? post)({
                body: note.body,
                quote: before,
                replacement: after,
                agent_id: null,
                mentions: [],
                parent_id: null,
              })
            }
          >
            {t(use ? "useIt" : "shareSuggestion")}
          </Button>
        )}
      </div>
    );
  });
}

function Change({ before, after }: { before?: string; after: string }) {
  return (
    <div className="bg-foreground/[0.04] space-y-1 rounded-xl px-3 py-2 whitespace-pre-wrap">
      {before && <del className="text-muted-foreground block">{before}</del>}
      <ins className="block no-underline">{after}</ins>
    </div>
  );
}

function CommentTime({ value }: { value: string }) {
  const format = useFormatter();
  const t = useTranslations("time");
  const locale = useLocale();
  const date = new Date(value);
  return (
    <time
      className="text-muted-foreground shrink-0 text-xs font-normal tabular-nums"
      dateTime={value}
      title={format.dateTime(date, { dateStyle: "full", timeStyle: "long" })}
    >
      {timeAgo(value, t, locale)}
    </time>
  );
}

function CommentAgent({ id }: { id: string }) {
  const { agents } = useAgents();
  const agent = agents.find((a) => a.id === id);
  return agent ? (
    <AgentAvatar
      agentId={id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="sm"
    />
  ) : (
    <Bot className="size-4" />
  );
}

function Author({ comment }: { comment: Comment }) {
  const t = useTranslations("appWorkspace");
  const name = comment.author || t("anonymous");
  return (
    <span className="flex min-w-0 items-center gap-2 text-sm font-medium">
      <EntityAvatar
        size="xs"
        seed={comment.author_id ?? comment.id}
        name={name}
        imageSrc={comment.author_id ? "/api/users/avatar/" + comment.author_id : undefined}
        ariaHidden
      />
      <span className="truncate">{name}</span>
      {comment.agent_id && <CommentAgent id={comment.agent_id} />}
      <CommentTime value={comment.created_at} />
      {comment.resolved && <Check aria-label={t("resolved")} className="size-4 shrink-0" />}
    </span>
  );
}

interface ThreadProps extends DiscussionDraft {
  id: string;
  version: string | null;
  comment: Comment;
  /** Everything said about the App: the replies are among it. */
  comments: Comment[];
  access: "view" | "comment" | "edit";
  disabled?: boolean;
  /** Opens the editor, where a suggestion on the published page can be taken. */
  edit?: () => void;
  /** Leaves out the quoted text, which a pin already stands beside. */
  pinned?: boolean;
}

/** One comment with what came of it: a suggested change, an agent's fix, the replies. */
export function CommentThread({
  id,
  version,
  comment,
  comments,
  access,
  disabled,
  edit,
  pinned,
  ...work
}: ThreadProps) {
  const t = useTranslations("appWorkspace");
  const user = useAuthStore((s) => s.user?.id);
  const save = useDiscussionActions(id, version, work);
  const [reply, setReply] = useState("");
  const { draft, refresh } = work;
  const busy = save.isPending || !!disabled;
  const editor = access === "edit";
  const canPost = access !== "view";
  const replies = comments.filter((one) => one.parent_id === comment.id);
  const decide = (accept: boolean, current: NonNullable<typeof draft>) =>
    save.mutate({ type: "decision", comment, accept, current });
  return (
    <div className="space-y-2.5 text-sm [overflow-wrap:anywhere]">
      <Author comment={comment} />
      {comment.quote && !pinned && (
        <blockquote className="text-muted-foreground line-clamp-3 border-s-2 ps-2 text-xs whitespace-pre-wrap">
          {comment.quote}
        </blockquote>
      )}
      <p className="whitespace-pre-wrap">{comment.body}</p>
      {comment.replacement !== null && (
        <>
          <Change before={pinned ? comment.quote : undefined} after={comment.replacement} />
          {comment.decision ? (
            <p className="text-muted-foreground text-xs">{t(comment.decision)}</p>
          ) : editor && draft && refresh ? (
            <div className="flex gap-1">
              <Button size="sm" disabled={busy} onClick={() => decide(true, draft)}>
                {t("useIt")}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => decide(false, draft)}
              >
                {t("reject")}
              </Button>
            </div>
          ) : (
            editor &&
            edit && (
              <Button size="sm" variant="outline" onClick={edit}>
                {t("edit")}
              </Button>
            )
          )}
        </>
      )}
      {comment.request_id && comment.author_id === user && canPost && !comment.resolved && (
        <AgentChanges
          requestId={comment.request_id}
          note={comment}
          all={comments}
          busy={busy}
          post={(note) => save.mutate({ type: "post", note })}
          use={
            editor && draft && refresh
              ? (note) => save.mutate({ type: "use", note, current: draft })
              : undefined
          }
        />
      )}
      {replies.map((one) => (
        <div key={one.id} className="space-y-1">
          <Author comment={one} />
          <p className="whitespace-pre-wrap">{one.body}</p>
        </div>
      ))}
      {canPost && (
        <div className="flex items-center gap-1">
          {!comment.resolved && (
            <form
              className="min-w-0 flex-1"
              onSubmit={(event) => {
                event.preventDefault();
                const body = reply.trim();
                if (!body || busy) return;
                save.mutate(
                  {
                    type: "post",
                    note: {
                      body,
                      quote: "",
                      replacement: null,
                      agent_id: null,
                      mentions: [],
                      parent_id: comment.id,
                    },
                  },
                  { onSuccess: () => setReply("") },
                );
              }}
            >
              <Input
                value={reply}
                maxLength={MAX_COMMENT}
                aria-label={t("reply")}
                placeholder={t("replyTo")}
                className="h-9"
                onChange={(event) => setReply(event.currentTarget.value)}
              />
            </form>
          )}
          {(editor || comment.author_id === user) && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => save.mutate({ type: "resolve", comment })}
            >
              {t(comment.resolved ? "reopen" : "resolve")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** Where a comment stands on the page: its author's face, which opens it. */
export function CommentPin({
  comment,
  open,
  narrow = false,
  style,
  onClick,
}: {
  comment: Comment;
  open: boolean;
  /** No room beside the text: a mark at the edge instead of the face. */
  narrow?: boolean;
  style: CSSProperties;
  onClick: () => void;
}) {
  const t = useTranslations("appWorkspace");
  const name = comment.author || t("anonymous");
  return (
    <button
      type="button"
      className={cn(
        "ring-background focus-visible:ring-ring pointer-events-auto absolute grid size-8 place-items-center rounded-full shadow-md ring-2 transition-transform outline-none hover:scale-110 aria-expanded:scale-110",
        narrow && "w-3 shadow-none ring-0",
      )}
      style={style}
      aria-label={[t("comments"), name, comment.quote].join(" · ")}
      aria-expanded={open}
      onClick={onClick}
    >
      {narrow ? (
        <span className="bg-foreground h-5 w-1.5 rounded-full" />
      ) : (
        <EntityAvatar
          size="sm"
          seed={comment.author_id ?? comment.id}
          name={name}
          imageSrc={comment.author_id ? "/api/users/avatar/" + comment.author_id : undefined}
          ariaHidden
        />
      )}
    </button>
  );
}

/** A comment read where it was made, beside its pin, with the page still in view. */
export function CommentBubble({
  id,
  version,
  threadId,
  at,
  onClose,
  ...work
}: DiscussionDraft & {
  id: string;
  version: string | null;
  threadId: string;
  at: { x: number; y: number };
  disabled?: boolean;
  edit?: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("appWorkspace");
  const { discussion } = useAppDiscussion(id, version);
  const bubble = useRef<HTMLDivElement>(null);
  const comment = discussion?.comments.find((one) => one.id === threadId);
  const ready = !!comment;
  // It opened on a press, so Escape has to reach it.
  useEffect(() => bubble.current?.focus({ preventScroll: true }), [ready]);
  if (!discussion || discussion.access === "hidden" || !comment) return null;
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Escape closes it, as in any dialog.
    <div
      ref={bubble}
      role="dialog"
      tabIndex={-1}
      aria-label={t("comments")}
      className="bg-popover animate-in fade-in zoom-in-95 pointer-events-auto absolute z-20 max-h-[min(26rem,calc(100%-1rem))] w-80 max-w-[calc(100%-1rem)] overflow-y-auto rounded-2xl border p-4 shadow-xl duration-150 outline-none"
      style={{
        left: "clamp(0.5rem, " + at.x + "px, max(0.5rem, 100% - 20.5rem))",
        top: "clamp(0.5rem, " + at.y + "px, max(0.5rem, 100% - 18rem))",
      }}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        onClose();
      }}
    >
      <IconButton className="absolute end-2 top-2" aria-label={t("close")} onClick={onClose}>
        <X />
      </IconButton>
      <CommentThread
        id={id}
        version={version}
        comment={comment}
        comments={discussion.comments}
        access={discussion.access}
        pinned
        {...work}
      />
    </div>
  );
}
