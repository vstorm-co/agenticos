"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { AtSign, Loader2, MessageSquare } from "lucide-react";
import { MarkdownContent } from "@/components/chat/markdown-content";
import {
  Button,
  ConfirmDialog,
  Input,
  ListCard,
  ListCardEmpty,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Textarea,
} from "@/components/ui";
import { useMembers } from "@/hooks";
import { useAgents } from "@/hooks/use-agents";
import { useRecordComments } from "@/hooks/use-record-page";
import { useUrlState } from "@/hooks/use-url-state";
import { qk } from "@/lib/query-keys";
import { getRunRequest } from "@/lib/tables-api";
import { cn, timeAgo } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import type { CommentMention, RecordComment, RecordCommentCreate } from "@/types/tables";
import { RecordSourceBadge } from "../record-source-badge";

const MAX_COMMENT = 10_000;

/** The members a body still names: a chip whose `@Name` was deleted from the text is dropped. */
export function namedIn(body: string, picked: readonly CommentMention[]): string[] {
  return [...new Set(picked.filter((person) => body.includes(`@${person.name}`)).map((p) => p.id))];
}

/**
 * A comment box with `@` for members, and with `asks` for one agent too, which
 * answers in the thread; `initial` seeds an edit, which asks nobody.
 */
function CommentBox({
  initial = "",
  initialMentions = [],
  submitLabel,
  focusOnMount = false,
  asks = false,
  pending,
  onSubmit,
  onCancel,
}: {
  initial?: string;
  initialMentions?: CommentMention[];
  submitLabel: string;
  /** Take focus when shown: a reply or an edit opens where the reader just clicked. */
  focusOnMount?: boolean;
  asks?: boolean;
  pending: boolean;
  onSubmit: (body: string, mentions: string[], agent?: CommentMention) => Promise<unknown>;
  onCancel?: () => void;
}) {
  const t = useTranslations("pages.tables.record.comments");
  const tCommon = useTranslations("common");
  const activeOrgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { members } = useMembers(activeOrgId);
  const [body, setBody] = useState(initial);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focusOnMount) field.current?.focus();
  }, [focusOnMount]);
  const [picked, setPicked] = useState<CommentMention[]>(initialMentions);
  const [mentioning, setMentioning] = useState(false);
  const [search, setSearch] = useState("");
  // One agent per comment: picking another replaces it.
  const [asked, setAsked] = useState<CommentMention | null>(null);
  const { agents: listed } = useAgents({ enabled: asks && mentioning });
  const agents = useMemo(
    () =>
      listed
        .filter((agent) => agent.status === "published" && (agent.kind ?? "agent") === "agent")
        .filter((agent) => agent.name.toLowerCase().includes(search.trim().toLowerCase()))
        .slice(0, 5)
        .map((agent) => ({ id: agent.id, name: agent.name })),
    [listed, search],
  );
  const people = useMemo(
    () =>
      members
        .map((member) => ({ id: member.user_id, name: member.full_name || member.email }))
        .filter((person) => person.name.toLowerCase().includes(search.trim().toLowerCase()))
        .slice(0, 8),
    [members, search],
  );
  const name = (named: CommentMention) => {
    setBody(
      (current) => `${current}${current && !current.endsWith(" ") ? " " : ""}@${named.name} `,
    );
    setMentioning(false);
    setSearch("");
  };
  const mention = (person: CommentMention) => {
    name(person);
    setPicked((current) =>
      current.some((p) => p.id === person.id) ? current : [...current, person],
    );
  };
  const ask = (agent: CommentMention) => {
    name(agent);
    setAsked(agent);
  };
  const trimmed = body.trim();
  const submit = () => {
    if (!trimmed || pending) return;
    // An agent whose `@Name` was deleted from the text is not asked.
    const agent = asked && trimmed.includes(`@${asked.name}`) ? asked : undefined;
    void onSubmit(trimmed, namedIn(trimmed, picked), agent).then(() => {
      setBody("");
      setPicked([]);
      setAsked(null);
    });
  };

  return (
    <div className="space-y-2">
      <Textarea
        ref={field}
        value={body}
        maxLength={MAX_COMMENT}
        rows={3}
        aria-label={t("label")}
        placeholder={t("placeholder")}
        onChange={(event) => setBody(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            submit();
          }
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Popover open={mentioning} onOpenChange={setMentioning}>
          <PopoverTrigger asChild>
            <Button type="button" variant="ghost" size="sm">
              <AtSign className="size-3.5" /> {t("mention")}
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-64 p-2">
            <Input
              value={search}
              aria-label={t("searchPeople")}
              placeholder={t("searchPeople")}
              onChange={(event) => setSearch(event.target.value)}
            />
            <ul className="mt-2 max-h-56 overflow-y-auto">
              {people.map((person) => (
                <li key={person.id}>
                  <button
                    type="button"
                    className="hover:bg-muted w-full truncate rounded px-2 py-1.5 text-left text-sm"
                    onClick={() => mention(person)}
                  >
                    {person.name}
                  </button>
                </li>
              ))}
              {people.length === 0 && (
                <li className="text-muted-foreground px-2 py-1.5 text-sm">{t("nobody")}</li>
              )}
            </ul>
            {asks && agents.length > 0 && (
              <>
                <p className="text-muted-foreground mt-2 px-2 text-xs">{t("agents")}</p>
                <ul aria-label={t("agents")}>
                  {agents.map((agent) => (
                    <li key={agent.id}>
                      <button
                        type="button"
                        className="hover:bg-muted w-full truncate rounded px-2 py-1.5 text-left text-sm"
                        onClick={() => ask(agent)}
                      >
                        {agent.name}
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </PopoverContent>
        </Popover>
        <div className="ml-auto flex gap-2">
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
        "space-y-1.5 rounded-md p-2",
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
          onSubmit={onSave}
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

const POLL_MS = 2000;

/** An agent asked in a comment, until its answer is in the thread or it says why not. */
function AgentAnswering({
  tableId,
  recordId,
  requestId,
  agent,
  onDone,
}: {
  tableId: string;
  recordId: string;
  requestId: string;
  agent: string;
  onDone: () => void;
}) {
  const t = useTranslations("pages.tables.record.comments");
  const queryClient = useQueryClient();
  const { data } = useQuery({
    queryKey: qk.tables.agentRun(tableId, recordId, requestId),
    queryFn: () => getRunRequest(requestId),
    refetchInterval: (query) =>
      query.state.data && !["queued", "running"].includes(query.state.data.status)
        ? false
        : POLL_MS,
  });
  const answered = data?.status === "completed" && data.result?.status === "completed";
  useEffect(() => {
    if (!answered) return;
    void queryClient
      .invalidateQueries({ queryKey: qk.tables.comments(tableId, recordId) })
      .then(onDone);
  }, [answered, queryClient, tableId, recordId, onDone]);
  if (answered) return null;
  const waiting = !data || data.status === "queued" || data.status === "running";
  return waiting ? (
    <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
      <Loader2 className="size-3.5 animate-spin" aria-hidden />
      {t("answering", { agent })}
    </p>
  ) : (
    <p role="alert" className="text-destructive flex flex-wrap items-center gap-2 text-sm">
      {t("notAnswered", { agent })} {data.error}
      <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={onDone}>
        {t("dismiss")}
      </Button>
    </p>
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
  const [deleting, setDeleting] = useState<RecordComment | null>(null);
  const [answering, setAnswering] = useState<{ id: string; agent: string }[]>([]);
  const settle = useCallback(
    (id: string) => setAnswering((current) => current.filter((ask) => ask.id !== id)),
    [],
  );
  const send = (comment: RecordCommentCreate, agent?: CommentMention) =>
    create.mutateAsync(agent ? { ...comment, ask_agent_id: agent.id } : comment).then((written) => {
      const asked = written.asked;
      if (agent && asked)
        setAnswering((current) => [...current, { id: asked.id, agent: agent.name }]);
    });
  const threads = useMemo(() => {
    const replies = new Map<string, RecordComment[]>();
    for (const comment of comments) {
      if (comment.parent_id === null) continue;
      replies.set(comment.parent_id, [...(replies.get(comment.parent_id) ?? []), comment]);
    }
    return comments
      .filter((comment) => comment.parent_id === null)
      .map((root) => ({ root, replies: replies.get(root.id) ?? [] }));
  }, [comments]);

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
      onSave={(body, mentions) =>
        update.mutateAsync({ id: comment.id, body, mentions }).then(() => setEditingId(null))
      }
      onDelete={() => setDeleting(comment)}
      onReply={onReply}
    />
  );

  return (
    <ListCard
      title={t("title")}
      counted={isLoading ? null : t("count", { count: comments.length })}
      data-tour="record-comments"
    >
      <div className="space-y-4 p-4">
        {error ? (
          <ListCardEmpty error={error} onRetry={() => void refetch()} />
        ) : !isLoading && threads.length === 0 ? (
          <ListCardEmpty icon={MessageSquare} title={t("none")} description={t("noneHint")} />
        ) : (
          <ol className="space-y-3">
            {threads.map(({ root, replies }) => (
              <li key={root.id} className="space-y-1">
                {item(root, () => setReplyingTo(root.id))}
                {(replies.length > 0 || replyingTo === root.id) && (
                  <div className="border-border ml-4 space-y-1 border-l pl-3">
                    {replies.map((reply) => item(reply, () => setReplyingTo(root.id)))}
                    {replyingTo === root.id && (
                      <CommentBox
                        submitLabel={t("reply")}
                        focusOnMount
                        pending={create.isPending}
                        onCancel={() => setReplyingTo(null)}
                        asks
                        onSubmit={(body, mentions, agent) =>
                          send({ body, mentions, parent_id: root.id }, agent).then(() =>
                            setReplyingTo(null),
                          )
                        }
                      />
                    )}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
        {answering.map((ask) => (
          <AgentAnswering
            key={ask.id}
            tableId={tableId}
            recordId={recordId}
            requestId={ask.id}
            agent={ask.agent}
            onDone={() => settle(ask.id)}
          />
        ))}
        <CommentBox
          submitLabel={t("send")}
          asks
          pending={create.isPending}
          onSubmit={(body, mentions, agent) => send({ body, mentions }, agent)}
        />
      </div>
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t("deleteTitle")}
        description={deleting?.parent_id === null ? t("deleteThread") : t("deleteOne")}
        confirmLabel={t("delete")}
        destructive
        onConfirm={() => {
          if (deleting) remove.mutate(deleting.id);
          setDeleting(null);
        }}
      />
    </ListCard>
  );
}
