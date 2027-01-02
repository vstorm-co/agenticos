"use client";

import { UndoRow } from "@/components/ui/undo-row";
import { useRemovalStore } from "@/stores/removal-store";
import { Spinner } from "@/components/ui/spinner";
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { MarkdownContent } from "@/components/chat/markdown-content";
import { MentionPalette } from "@/components/chat/mention-palette";
import { Button, ListCard, ListCardEmpty, Textarea } from "@/components/ui";
import { useMembers } from "@/hooks";
import { useAgents } from "@/hooks/use-agents";
import { useRecordCommentAnswers, useRecordComments } from "@/hooks/use-record-page";
import { useUrlState } from "@/hooks/use-url-state";
import {
  hasMentionToken,
  insertMention,
  matching,
  mentionAt,
  type MentionQuery,
} from "@/lib/mentions";
import { cn, timeAgo } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import type {
  CommentMention,
  RecordComment,
  RecordCommentAnswer,
  RecordCommentCreate,
} from "@/types/tables";
import type { Mentionable } from "@/types/mention";
import { writesInTables } from "../directives/agent-draft";
import { RecordSourceBadge } from "../record-source-badge";

const MAX_COMMENT = 10_000;

/** The members a body still names: a chip whose `@Name` was deleted from the text is dropped. */
export function namedIn(body: string, picked: readonly CommentMention[]): string[] {
  return [
    ...new Set(picked.filter((person) => hasMentionToken(body, person.name)).map((p) => p.id)),
  ];
}

/**
 * A comment box where `@` names a member - and with `asks`, one agent, which
 * answers in the thread - from the menu the chat composer opens; `initial`
 * seeds an edit, which asks nobody.
 */
function CommentBox({
  initial = "",
  initialMentions = [],
  submitLabel,
  focusOnMount = false,
  asks = false,
  pending,
  replaces = false,
  onSubmit,
  onEmptied,
  onCancel,
}: {
  initial?: string;
  initialMentions?: CommentMention[];
  submitLabel: string;
  /** Take focus when shown: a reply or an edit opens where the reader just clicked. */
  focusOnMount?: boolean;
  asks?: boolean;
  pending: boolean;
  /** An edit: the field is the whole comment, so it holds still while it saves. */
  replaces?: boolean;
  onSubmit: (body: string, mentions: string[], agent?: CommentMention) => Promise<unknown>;
  /** A send that left the field empty: a reply or an edit box closes then, and only then. */
  onEmptied?: () => void;
  onCancel?: () => void;
}) {
  const t = useTranslations("pages.tables.record.comments");
  const tCommon = useTranslations("common");
  const activeOrgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { members, isLoading: membersLoading, error: membersError } = useMembers(activeOrgId);
  const [body, setBody] = useState(initial);
  // What the field holds when a slow send comes back, which may be more than was sent.
  const latest = useRef(body);
  useEffect(() => {
    latest.current = body;
  }, [body]);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focusOnMount) field.current?.focus();
  }, [focusOnMount]);
  const [picked, setPicked] = useState<CommentMention[]>(initialMentions);
  // One agent per comment: picking another replaces it.
  const [asked, setAsked] = useState<CommentMention | null>(null);
  const [query, setQuery] = useState<MentionQuery | null>(null);
  // Where the caret goes once a picked mention is in the field: after its space.
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current === null || !field.current) return;
    field.current.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [body]);
  const [index, setIndex] = useState(0);
  const menuId = useId();
  const { agents: listed, isLoading: agentsLoading } = useAgents({
    enabled: asks && query !== null,
  });
  const offered = useMemo<Mentionable[]>(
    () => [
      ...members.map((member) => ({
        kind: "member" as const,
        id: member.user_id,
        name: member.full_name || member.email,
      })),
      ...(asks
        ? listed.filter(writesInTables).map((agent) => ({
            kind: "agent" as const,
            id: agent.id,
            name: agent.name,
            slug: agent.slug,
            has_avatar: agent.has_avatar,
          }))
        : []),
    ],
    [members, listed, asks],
  );
  const matches = useMemo(
    () => (query === null ? [] : matching(offered, query.query).slice(0, 12)),
    [offered, query],
  );
  const pick = (item: Mentionable, at: MentionQuery) => {
    const next = insertMention(body, at, item);
    setBody(next.text);
    setQuery(null);
    const named = { id: item.id, name: item.name };
    if (item.kind === "agent") setAsked(named);
    else
      setPicked((current) =>
        current.some((person) => person.id === item.id) ? current : [...current, named],
      );
    caret.current = next.caret;
  };
  const trimmed = body.trim();
  const submit = () => {
    if (!trimmed || pending) return;
    // An agent whose `@Name` was deleted from the text is not asked.
    const agent = asked && hasMentionToken(trimmed, asked.name) ? asked : undefined;
    const sent = body;
    void onSubmit(trimmed, namedIn(trimmed, picked), agent).then(() => {
      // Only what was sent is cleared: words typed while it was on its way stay.
      const now = latest.current;
      const rest = now.startsWith(sent) ? now.slice(sent.length).trimStart() : now;
      setBody(rest);
      if (rest === "") {
        setPicked([]);
        setAsked(null);
        onEmptied?.();
      }
    });
  };
  const menuOpen = query !== null;

  return (
    <div className="space-y-2">
      <Textarea
        ref={field}
        value={body}
        readOnly={replaces && pending}
        maxLength={MAX_COMMENT}
        rows={1}
        className={onCancel ? undefined : "min-h-12"}
        aria-label={t("label")}
        placeholder={t("placeholder")}
        role="combobox"
        aria-expanded={menuOpen}
        aria-controls={menuOpen ? menuId : undefined}
        aria-autocomplete="list"
        aria-activedescendant={menuOpen && matches.length ? `${menuId}-${index}` : undefined}
        onChange={(event) => {
          setBody(event.target.value);
          setQuery(mentionAt(event.target.value, event.target.selectionStart));
          setIndex(0);
        }}
        onSelect={(event) =>
          setQuery(mentionAt(event.currentTarget.value, event.currentTarget.selectionStart))
        }
        onBlur={() => setQuery(null)}
        onKeyDown={(event) => {
          if (query !== null) {
            if (matches.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
              event.preventDefault();
              const step = event.key === "ArrowDown" ? 1 : -1;
              setIndex((current) => (current + step + matches.length) % matches.length);
              return;
            }
            if (matches.length && (event.key === "Enter" || event.key === "Tab")) {
              event.preventDefault();
              pick(matches[index] ?? matches[0]!, query);
              return;
            }
            if (event.key === "Escape") {
              event.preventDefault();
              setQuery(null);
              return;
            }
          }
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            submit();
          }
        }}
      />
      {query !== null && (
        <MentionPalette
          id={menuId}
          placement="inline"
          items={matches}
          selectedIndex={index}
          onSelectIndex={setIndex}
          onPick={(item) => pick(item, query)}
          isLoading={membersLoading || (asks && agentsLoading)}
          failed={Boolean(membersError)}
        />
      )}
      {/* Nothing to send yet is no button: an empty box is one line. */}
      <div
        className={cn(
          "flex flex-wrap items-center justify-end gap-2",
          !onCancel && !trimmed && "hidden",
        )}
      >
        {onCancel && (
          <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
            {tCommon("cancel")}
          </Button>
        )}
        <Button type="button" size="sm" disabled={!trimmed || pending} onClick={submit}>
          {submitLabel}
        </Button>
      </div>
    </div>
  );
}

function CommentItem({
  comment,
  highlighted,
  editing,
  pending,
  onEdit,
  onCancelEdit,
  onSave,
  onDelete,
  onReply,
}: {
  comment: RecordComment;
  highlighted: boolean;
  editing: boolean;
  pending: boolean;
  onEdit: () => void;
  onCancelEdit: () => void;
  onSave: (body: string, mentions: string[]) => Promise<unknown>;
  onDelete: () => void;
  onReply?: () => void;
}) {
  const t = useTranslations("pages.tables.record.comments");
  const tTime = useTranslations("time");
  const locale = useLocale();
  return (
    <div
      id={`comment-${comment.id}`}
      className={cn(
        "space-y-2 rounded-md p-2",
        highlighted && "bg-primary/5 ring-primary/30 ring-1",
      )}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <RecordSourceBadge source={comment.author} />
        <span className="text-muted-foreground text-xs">
          {timeAgo(comment.created_at, tTime, locale)}
          {comment.edited_at && ` · ${t("edited")}`}
        </span>
      </div>
      {editing ? (
        <CommentBox
          initial={comment.body}
          initialMentions={comment.mentions}
          submitLabel={t("save")}
          focusOnMount
          pending={pending}
          replaces
          onSubmit={onSave}
          onEmptied={onCancelEdit}
          onCancel={onCancelEdit}
        />
      ) : (
        <div className="text-sm">
          <MarkdownContent content={comment.body} inertImages />
        </div>
      )}
      {!editing && (
        <div className="flex gap-3">
          {onReply && (
            <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={onReply}>
              {t("reply")}
            </Button>
          )}
          {comment.can_edit && (
            <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={onEdit}>
              {t("edit")}
            </Button>
          )}
          {comment.can_delete && (
            <Button
              variant="link"
              size="sm"
              className="text-destructive h-auto p-0 text-xs"
              onClick={onDelete}
            >
              {t("delete")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * An agent the reader asked, while it answers and then with its answer, which only
 * the reader sees until they post it in the thread as the agent or dismiss it.
 */
function AgentAnswer({
  answer,
  pending,
  onPost,
  onDismiss,
}: {
  answer: RecordCommentAnswer;
  pending: boolean;
  onPost: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslations("pages.tables.record.comments");
  const agent = answer.agent_name || t("anAgent");
  const { request } = answer;
  // What posting writes, as the server will write it: an answer longer than a
  // comment is shown cut, as it lands (#3959 review).
  const output = answer.comment ?? "";
  if (request.status === "queued" || request.status === "running")
    return (
      <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner className="size-3.5" aria-hidden />
        {t("answering", { agent })}
      </p>
    );
  if (!output)
    return (
      <p role="alert" className="text-destructive-ink flex flex-wrap items-center gap-2 text-sm">
        {t("notAnswered", { agent })} {request.error}
        <Button
          variant="link"
          size="sm"
          className="h-auto p-0 text-xs"
          disabled={pending}
          onClick={onDismiss}
        >
          {t("dismiss")}
        </Button>
      </p>
    );
  return (
    <div
      className="border-border space-y-2 rounded-md border border-dashed p-2"
      data-agent-answer={request.id}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <span className="font-medium">{agent}</span>
        <span className="text-muted-foreground text-xs">{t("answerDraft")}</span>
      </div>
      <div className="text-sm">
        <MarkdownContent content={output} inertImages />
      </div>
      {answer.shortened && <p className="text-muted-foreground text-xs">{t("answerShortened")}</p>}
      <div className="flex gap-3">
        <Button size="sm" disabled={pending} onClick={onPost}>
          {t("postAnswer")}
        </Button>
        <Button variant="ghost" size="sm" disabled={pending} onClick={onDismiss}>
          {t("discardAnswer")}
        </Button>
      </div>
    </div>
  );
}

/**
 * The record's conversation: threads one level deep, open to anyone who can see
 * the table. A link to a comment (`?comment=`) scrolls to it and marks it.
 */
export function RecordComments({ tableId, recordId }: { tableId: string; recordId: string }) {
  const t = useTranslations("pages.tables.record.comments");
  const { comments, isLoading, error, refetch, create, update, remove } = useRecordComments(
    tableId,
    recordId,
  );
  const [linked] = useUrlState("comment");
  const [replyingTo, setReplyingTo] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const undoable = useRemovalStore((state) => state.remove);
  const {
    answers,
    error: answersError,
    refetch: refetchAnswers,
    post,
    dismiss,
  } = useRecordCommentAnswers(tableId, recordId);
  const deciding = post.isPending || dismiss.isPending;
  const send = (comment: RecordCommentCreate, agent?: CommentMention) =>
    create.mutateAsync(agent ? { ...comment, ask_agent_id: agent.id } : comment);
  const threads = useMemo(() => {
    const replies = new Map<string, RecordComment[]>();
    for (const comment of comments) {
      if (comment.parent_id === null) continue;
      replies.set(comment.parent_id, [...(replies.get(comment.parent_id) ?? []), comment]);
    }
    return comments
      .filter((comment) => comment.parent_id === null)
      .map((root) => ({ root, replies: replies.get(root.id) ?? [] }))
      .reverse();
  }, [comments]);
  // An answer shows in its thread; one whose thread was deleted meanwhile, below them all.
  const roots = new Set(threads.map(({ root }) => root.id));
  const answerItem = (answer: RecordCommentAnswer) => (
    <AgentAnswer
      key={answer.request.id}
      answer={answer}
      pending={deciding}
      onPost={() => post.mutate(answer.request.id)}
      onDismiss={() => dismiss.mutate(answer.request.id)}
    />
  );

  useEffect(() => {
    if (!linked || isLoading) return;
    document.getElementById(`comment-${linked}`)?.scrollIntoView({ block: "center" });
  }, [linked, isLoading]);

  const item = (comment: RecordComment, onReply?: () => void) => (
    <CommentItem
      key={comment.id}
      comment={comment}
      highlighted={comment.id === linked}
      editing={editingId === comment.id}
      pending={update.isPending}
      onEdit={() => setEditingId(comment.id)}
      onCancelEdit={() => setEditingId(null)}
      onSave={(body, mentions) => update.mutateAsync({ id: comment.id, body, mentions })}
      onDelete={() => undoable(`comment:${comment.id}`, () => remove.mutateAsync(comment.id))}
      onReply={onReply}
    />
  );

  return (
    <ListCard bare title={t("title")} data-tour="record-comments">
      <div className="space-y-4 px-(--card-pad) py-3">
        {/* On top, with the newest thread under it: writing is what the card is
            for, and a long discussion pushed the box below the fold. */}
        <CommentBox
          submitLabel={t("send")}
          asks
          pending={create.isPending}
          onSubmit={(body, mentions, agent) => send({ body, mentions }, agent)}
        />
        {error ? (
          <ListCardEmpty error={error} onRetry={() => void refetch()} />
        ) : threads.length === 0 ? null : (
          <ol className="space-y-3">
            {threads.map(({ root, replies }) => {
              const waiting = answers.filter((answer) => answer.thread_id === root.id);
              return (
                <li key={root.id}>
                  <UndoRow removalKey={`comment:${root.id}`} name={root.body}>
                    <div className="space-y-1">
                      {item(root, () => setReplyingTo(root.id))}
                      {(replies.length > 0 || waiting.length > 0 || replyingTo === root.id) && (
                        <div className="border-border ml-4 space-y-1 border-l pl-3">
                          {replies.map((reply) => (
                            <UndoRow
                              key={reply.id}
                              removalKey={`comment:${reply.id}`}
                              name={reply.body}
                            >
                              {item(reply, () => setReplyingTo(root.id))}
                            </UndoRow>
                          ))}
                          {waiting.map(answerItem)}
                          {replyingTo === root.id && (
                            <CommentBox
                              submitLabel={t("reply")}
                              focusOnMount
                              pending={create.isPending}
                              onCancel={() => setReplyingTo(null)}
                              asks
                              onSubmit={(body, mentions, agent) =>
                                send({ body, mentions, parent_id: root.id }, agent)
                              }
                              onEmptied={() => setReplyingTo(null)}
                            />
                          )}
                        </div>
                      )}
                    </div>
                  </UndoRow>
                </li>
              );
            })}
          </ol>
        )}
        {answers.filter((answer) => !roots.has(answer.thread_id)).map(answerItem)}
        {answersError && !error && (
          <ListCardEmpty error={answersError} onRetry={() => void refetchAnswers()} />
        )}
      </div>
    </ListCard>
  );
}
