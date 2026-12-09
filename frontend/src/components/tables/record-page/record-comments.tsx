"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { AtSign, MessageSquare } from "lucide-react";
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
import { useRecordComments } from "@/hooks/use-record-page";
import { useUrlState } from "@/hooks/use-url-state";
import { cn, timeAgo } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import type { CommentMention, RecordComment } from "@/types/tables";
import { RecordSourceBadge } from "../record-source-badge";

const MAX_COMMENT = 10_000;

/** The members a body still names: a chip whose `@Name` was deleted from the text is dropped. */
export function namedIn(body: string, picked: readonly CommentMention[]): string[] {
  return [...new Set(picked.filter((person) => body.includes(`@${person.name}`)).map((p) => p.id))];
}

/** A comment box with `@` for members; `initial` seeds an edit. */
function CommentBox({
  initial = "",
  initialMentions = [],
  submitLabel,
  focusOnMount = false,
  pending,
  onSubmit,
  onCancel,
}: {
  initial?: string;
  initialMentions?: CommentMention[];
  submitLabel: string;
  /** Take focus when shown: a reply or an edit opens where the reader just clicked. */
  focusOnMount?: boolean;
  pending: boolean;
  onSubmit: (body: string, mentions: string[]) => Promise<unknown>;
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
  const people = useMemo(
    () =>
      members
        .map((member) => ({ id: member.user_id, name: member.full_name || member.email }))
        .filter((person) => person.name.toLowerCase().includes(search.trim().toLowerCase()))
        .slice(0, 8),
    [members, search],
  );
  const mention = (person: CommentMention) => {
    setBody(
      (current) => `${current}${current && !current.endsWith(" ") ? " " : ""}@${person.name} `,
    );
    setPicked((current) =>
      current.some((p) => p.id === person.id) ? current : [...current, person],
    );
    setMentioning(false);
    setSearch("");
  };
  const trimmed = body.trim();
  const submit = () => {
    if (!trimmed || pending) return;
    void onSubmit(trimmed, namedIn(trimmed, picked)).then(() => {
      setBody("");
      setPicked([]);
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
                        onSubmit={(body, mentions) =>
                          create
                            .mutateAsync({ body, mentions, parent_id: root.id })
                            .then(() => setReplyingTo(null))
                        }
                      />
                    )}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
        <CommentBox
          submitLabel={t("send")}
          pending={create.isPending}
          onSubmit={(body, mentions) => create.mutateAsync({ body, mentions })}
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
