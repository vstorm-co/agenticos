"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEventHandler,
} from "react";
import { AtSign, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { ComposerEditor, type ComposerEditorHandle } from "@/components/chat/composer-editor";
import { MentionPalette } from "@/components/chat/mention-palette";
import { Button, IconButton, Spinner, Textarea } from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { useMembers } from "@/hooks/use-members";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import {
  insertMention,
  matching,
  mentionAt,
  stillMentioned,
  type MentionQuery,
} from "@/lib/mentions";
import { useAuthStore, useOrgStore } from "@/stores";
import type { Mentionable } from "@/types/mention";
import {
  useAppDiscussion,
  useDiscussionActions,
  type DiscussionDraft,
  type Note,
} from "./app-discussion";
import { CommentThread, MAX_COMMENT } from "./comment-thread";

interface ReviewProps extends DiscussionDraft {
  compose?: number;
  id: string;
  version: string | null;
  quote: string;
  clearQuote: () => void;
  close: () => void;
  threadId: string | null;
  edit?: () => void;
  disabled?: boolean;
  toggle?: () => void;
}

const MAX_COMMENT_MENTIONS = 12;

function useCommentOptions(query: MentionQuery | null, allowAgent: boolean) {
  const org = useOrgStore((s) => s.activeOrgId);
  const people = useMembers(query ? (org ?? "") : "");
  const agents = useAgents({ enabled: !!query && allowAgent });
  if (!query) return { items: [], isLoading: false, failed: false };
  const options: Mentionable[] = people.members.map((member) => ({
    kind: "member",
    id: member.user_id,
    name: member.full_name || member.email,
    detail: member.full_name ? member.email : null,
    has_avatar: !!member.avatar_url,
    avatar_color: member.avatar_color,
  }));
  if (allowAgent) {
    for (const agent of agents.agents) {
      if (!agent.can_run || agent.status !== "published" || (agent.kind ?? "agent") !== "agent")
        continue;
      options.push({
        kind: "agent",
        id: agent.id,
        name: agent.name,
        detail: agent.description,
        slug: agent.slug,
        has_avatar: agent.has_avatar,
        avatar_color: agent.avatar_color,
      });
    }
  }
  return {
    items: matching(options, query.query),
    isLoading: people.isLoading || (allowAgent && agents.isLoading),
    failed: Boolean(people.error || (allowAgent && agents.error)),
  };
}

function WriteComment({
  compose,
  quote,
  clearQuote,
  send,
  busy,
}: {
  compose?: number;
  quote: string;
  clearQuote: () => void;
  send: (note: Note) => void;
  busy: boolean;
}) {
  const t = useTranslations("appWorkspace");
  const [body, setBody] = useState("");
  const [replacement, setReplacement] = useState<string | null>(null);
  const [mentions, setMentions] = useState<Mentionable[]>([]);
  const [query, setQuery] = useState<MentionQuery | null>(null);
  const [index, setIndex] = useState(0);
  const field = useRef<ComposerEditorHandle>(null);
  const caret = useRef<number | null>(null);
  const menuId = useId();
  const nav = useTranslations("nav");
  const common = useTranslations("common");
  const agent = mentions.find((m) => m.kind === "agent");
  const anchor = quote.trim().slice(0, MAX_COMMENT);
  const propose = !!anchor && !agent;
  const options = useCommentOptions(query, propose && replacement === null);
  const selected = index < options.items.length ? index : 0;
  const tooLong = body.length > MAX_COMMENT;
  const disabled =
    busy || tooLong || !body.trim() || (!!agent && !anchor) || (propose && replacement === anchor);
  const canMention = !busy && mentions.length < MAX_COMMENT_MENTIONS;
  useLayoutEffect(() => {
    if (caret.current === null) return;
    field.current?.setCaret(caret.current);
    caret.current = null;
  }, [body]);
  const change = (next: string, at: number) => {
    const named = stillMentioned(next, mentions);
    setBody(next);
    setMentions(named);
    setQuery(named.length < MAX_COMMENT_MENTIONS ? mentionAt(next, at) : null);
    setIndex(0);
  };
  const pick = (item: Mentionable) => {
    if (!query || !canMention) return;
    // Chips are rebuilt from their visible tokens after each edit. Keep
    // namesakes distinct without putting a member's email in the comment.
    const existing = mentions.find((m) => m.id === item.id && m.kind === item.kind);
    let name = item.name;
    for (let suffix = 2; mentions.some((m) => m.name === name); suffix++) {
      name = `${item.name} (${suffix})`;
    }
    const picked = existing ?? { ...item, name };
    const next = insertMention(body, query, picked);
    if (next.text.length > MAX_COMMENT) return;
    setBody(next.text);
    setQuery(null);
    if (!existing) setMentions([...mentions, picked]);
    caret.current = next.caret;
  };
  const sendOnEnter: KeyboardEventHandler<HTMLElement> = (event) => {
    if (event.nativeEvent.isComposing || event.keyCode === 229 || event.defaultPrevented) return;
    if (query) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setQuery(null);
        return;
      }
      const count = options.items.length;
      if (count && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        setIndex((selected + (event.key === "ArrowDown" ? 1 : -1) + count) % count);
        return;
      }
      if (!event.shiftKey && (event.key === "Enter" || event.key === "Tab")) {
        const item = options.items[selected];
        if (item || event.key === "Enter") event.preventDefault();
        if (item && !event.repeat) pick(item);
        return;
      }
    }
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    if (!event.repeat && !disabled) event.currentTarget.closest("form")?.requestSubmit();
  };
  const focused = useRef(0);
  useEffect(() => {
    if (compose && compose !== focused.current && !busy && anchor) {
      focused.current = compose;
      field.current?.focus();
    }
  }, [compose, busy, anchor]);
  const clear = () => {
    clearQuote();
    setReplacement(null);
  };
  return (
    <form
      className="bg-background flex min-h-0 flex-col gap-2 p-3 max-md:p-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (disabled) return;
        send({
          body: body.trim(),
          quote: anchor,
          agent_id: agent?.id ?? null,
          replacement: propose ? replacement : null,
          parent_id: null,
          mentions: mentions.filter((m) => m.kind === "member").map((m) => m.id),
        });
      }}
    >
      {query && (
        <MentionPalette
          id={menuId}
          placement="inline"
          labels={{
            menu: t("mention"),
            agent: nav("agents"),
            loading: common("loading"),
            failed: t("requestFailed"),
            nothing: nav("noMatches"),
          }}
          items={options.items}
          selectedIndex={selected}
          onSelectIndex={setIndex}
          onPick={pick}
          isLoading={options.isLoading}
          failed={options.failed}
        />
      )}
      <div className="bg-foreground/[0.04] border-foreground/10 focus-within:border-foreground/25 max-h-[min(42dvh,22rem)] shrink-0 space-y-1 overflow-y-auto rounded-2xl border p-2 transition-colors">
        {anchor && (
          <div className="text-muted-foreground flex items-start justify-between gap-2 rounded-md border-s-2 ps-2 text-xs">
            <span className="line-clamp-3 break-words">{anchor}</span>
            <IconButton type="button" aria-label={t("clear")} onClick={clear}>
              <X />
            </IconButton>
          </div>
        )}
        <div className="px-1.5">
          <ComposerEditor
            ref={field}
            onBlur={() => setQuery(null)}
            onKeyDown={sendOnEnter}
            disabled={busy}
            value={body}
            mentions={mentions}
            placeholder={t("comment")}
            suggestions={
              query
                ? { id: menuId, activeIndex: options.items.length ? selected : undefined }
                : undefined
            }
            className="sm:min-h-14 sm:text-sm"
            onChange={change}
          />
        </div>
        {propose && replacement !== null && (
          <Textarea
            value={replacement}
            onKeyDown={sendOnEnter}
            maxLength={MAX_COMMENT}
            aria-label={t("replacement")}
            placeholder={t("replacement")}
            onChange={(e) => setReplacement(e.target.value)}
          />
        )}
        <div className="flex flex-wrap items-center gap-1">
          <IconButton
            type="button"
            aria-label={t("mention")}
            disabled={!canMention || body.length >= MAX_COMMENT - 1}
            onClick={() => {
              const at = field.current?.selection()?.to ?? body.length;
              const prefix = body.slice(0, at);
              const before = prefix + (prefix && !/\s$/.test(prefix) ? " @" : "@");
              field.current?.focus();
              change(before + body.slice(at), before.length);
              caret.current = before.length;
            }}
          >
            <AtSign />
          </IconButton>
          {propose && (
            <Button
              size="sm"
              variant="ghost"
              type="button"
              aria-pressed={replacement !== null}
              onClick={() => setReplacement(replacement === null ? "" : null)}
            >
              {t(replacement === null ? "suggest" : "cancel")}
            </Button>
          )}
          {tooLong && (
            <span role="alert" className="text-destructive-ink ms-auto text-xs tabular-nums">
              {body.length} / {MAX_COMMENT}
            </span>
          )}
          <Button type="submit" className="ms-auto" size="sm" disabled={disabled}>
            {t(agent ? "ask" : "post")}
          </Button>
        </div>
      </div>
      {!anchor && (
        <p className="text-muted-foreground hidden text-xs md:block">{t("selectHint")}</p>
      )}
    </form>
  );
}

/** Everything said about one App, beside it. */
export function AppReview({
  compose,
  id,
  version,
  quote,
  clearQuote,
  close,
  threadId,
  edit,
  disabled,
  toggle,
  ...work
}: ReviewProps) {
  const t = useTranslations("appWorkspace");
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const [form, setForm] = useState(0);
  const { query, discussion } = useAppDiscussion(id, version);
  const save = useDiscussionActions(id, version, work);
  // During an outage what is being typed stays, only what was read is put away.
  const access = discussion && discussion.access !== "hidden" ? discussion.access : null;
  const canPost = access === "edit" || access === "comment";
  const comments = discussion?.comments ?? [];
  const busy = save.isPending || !!disabled || query.isError;
  const phone = usePhoneLayout();
  const focus = useRef<HTMLDivElement>(null);
  const target = comments.find((c) => c.id === threadId);
  const targetId = target?.parent_id ?? target?.id;
  const threads = comments.filter((c) => !c.parent_id);
  // A phone sheet often fits only one thread. Start at its heading even
  // when a deep link points to a reply in the last thread.
  if (phone && targetId) {
    threads.sort((a, b) => Number(b.id === targetId) - Number(a.id === targetId));
  }
  useEffect(() => {
    if (targetId) focus.current?.scrollIntoView?.({ block: phone ? "start" : "nearest" });
  }, [targetId, phone]);
  return (
    <aside
      aria-label={t("comments")}
      className="bg-background motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-2 md:motion-safe:slide-in-from-right-2 md:bg-panel absolute inset-x-0 bottom-0 z-10 flex h-[min(60dvh,100%)] min-h-0 flex-col overflow-hidden rounded-t-2xl border shadow-xl max-md:focus-within:min-h-[min(24rem,100%)] md:static md:z-auto md:me-2 md:mb-2 md:h-auto md:w-88 md:shrink-0 md:rounded-2xl md:border-0 md:shadow-none"
    >
      <header className="flex items-center gap-2 px-4 py-1.5 text-sm font-medium md:py-3">
        {t("comments")}
        <IconButton className="ms-auto" aria-label={t("close")} onClick={close}>
          <X />
        </IconButton>
      </header>
      {toggle && (
        <div className="bg-muted m-2 grid grid-cols-2 gap-1 rounded-xl p-1" data-view-switch>
          {(["privateNotes", "latest"] as const).map((label, i) => (
            <Button
              size="sm"
              key={label}
              variant="ghost"
              aria-pressed={i === Number(!!version)}
              className="aria-pressed:bg-background"
              onClick={() => {
                if (i !== Number(!!version)) toggle();
              }}
            >
              {t(label)}
            </Button>
          ))}
        </div>
      )}
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain p-3 text-sm max-md:pt-1">
        {query.isLoading ? (
          <Spinner />
        ) : access === null || query.isError ? (
          <p role="alert">{t("requestFailed")}</p>
        ) : comments.length === 0 ? (
          <p className="text-muted-foreground py-6 text-center">{t("noComments")}</p>
        ) : (
          threads.map((c) => (
            <div
              key={c.id}
              ref={c.id === targetId ? focus : undefined}
              className="data-[linked=true]:bg-foreground/5 rounded-2xl p-3 transition-colors"
              data-linked={c.id === targetId}
            >
              <CommentThread
                id={id}
                version={version}
                comment={c}
                comments={comments}
                access={access}
                disabled={disabled}
                edit={edit}
                {...work}
              />
            </div>
          ))
        )}
      </div>
      {canPost && (
        <WriteComment
          key={[org, generation, id, version, form].join(":")}
          compose={compose}
          quote={quote}
          clearQuote={clearQuote}
          busy={busy}
          send={(note) =>
            save.mutate(
              { type: "post", note },
              {
                onSuccess: () => {
                  setForm((n) => n + 1);
                  clearQuote();
                },
              },
            )
          }
        />
      )}
    </aside>
  );
}
