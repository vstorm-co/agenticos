"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEventHandler,
} from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AtSign, Bot, Check, ChevronDown, CornerDownRight, MessageSquare, X } from "lucide-react";
import Link from "next/link";
import type { AgentRun, RunTranscript } from "@/types/runs";
import { ROUTES } from "@/lib/constants";
import { useFormatter, useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ComposerEditor, type ComposerEditorHandle } from "@/components/chat/composer-editor";
import { MentionPalette } from "@/components/chat/mention-palette";
import {
  insertMention,
  matching,
  mentionAt,
  stillMentioned,
  type MentionQuery,
} from "@/lib/mentions";
import type { Mentionable } from "@/types/mention";
import { Button, EntityAvatar, IconButton, Textarea, Spinner } from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { useMembers } from "@/hooks/use-members";
import { revisionOf, type Draft } from "@/hooks/use-app-workspace";
import { apiClient } from "@/lib/api-client";
import { ApiError, getErrorMessage, SessionChangedError } from "@/lib/api-error";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { getRunRequest } from "@/lib/tables-api";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";

interface Comment {
  id: string;
  author_id: string | null;
  author: string;
  agent_id: string | null;
  request_id?: string | null;
  parent_id: string | null;
  quote: string;
  body: string;
  replacement: string | null;
  decision: "accepted" | "rejected" | null;
  resolved: boolean;
  created_at: string;
}
interface Discussion {
  access: "hidden" | "view" | "comment" | "edit";
  comments: Comment[];
}
interface ReviewProps {
  compose?: number;
  id: string;
  version: string | null;
  quote: string;
  clearQuote: () => void;
  close: () => void;
  threadId: string | null;
  edit?: () => void;
  draft?: Draft;
  refresh?: () => void;
  disabled?: boolean;
  savedRevision?: () => Promise<Draft | null>;
  toggle?: () => void;
}
interface Note {
  body: string;
  quote: string;
  replacement: string | null;
  parent_id: string | null;
  agent_id: string | null;
  mentions: string[];
}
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
  all,
  busy,
}: {
  requestId: string;
  note: Comment;
  post: (note: Note) => void;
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
      <div key={before} className="bg-muted space-y-2 rounded-xl p-3">
        <del className="text-muted-foreground block">{before}</del>
        <ins className="block no-underline">{after}</ins>
        {shared ? (
          <Check className="size-4" aria-label={t("saved")} />
        ) : (
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() =>
              post({
                body: note.body,
                quote: before,
                replacement: after,
                agent_id: null,
                mentions: [],
                parent_id: null,
              })
            }
          >
            {t("shareSuggestion")}
          </Button>
        )}
      </div>
    );
  });
}

const MAX_COMMENT = 8000;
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

function CommentTime({ value }: { value: string }) {
  const format = useFormatter();
  const date = new Date(value);
  return (
    <time
      className="text-muted-foreground shrink-0 text-[11px] font-normal tabular-nums"
      dateTime={value}
      title={format.dateTime(date, { dateStyle: "full", timeStyle: "long" })}
    >
      {format.dateTime(date, {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })}
    </time>
  );
}

function WriteComment({
  compose,
  reply,
  cancelReply,
  quote,
  clearQuote,
  send,
  busy,
}: {
  compose?: number;
  reply: Comment | null;
  cancelReply: () => void;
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
  const anchor = reply ? "" : quote.trim().slice(0, MAX_COMMENT);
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
          parent_id: reply?.id ?? null,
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
        {(reply || anchor) && (
          <div className="text-muted-foreground flex items-start justify-between gap-2 rounded-md border-s-2 ps-2 text-xs">
            <span className="line-clamp-3 break-words">{reply ? reply.body : anchor}</span>
            <IconButton type="button" aria-label={t("clear")} onClick={reply ? cancelReply : clear}>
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
            placeholder={t(reply ? "reply" : "comment")}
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
            <span role="alert" className="text-destructive ms-auto text-xs tabular-nums">
              {body.length} / {MAX_COMMENT}
            </span>
          )}
          <Button type="submit" className="ms-auto" size="sm" disabled={disabled}>
            {t(agent ? "ask" : "post")}
          </Button>
        </div>
      </div>
      {!anchor && !reply && (
        <p className="text-muted-foreground hidden text-xs md:block">{t("selectHint")}</p>
      )}
    </form>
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

export function useAppDiscussion(id: string, version: string | null, enabled = true) {
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const path = "/apps/" + id + "/comments";
  const query = useQuery({
    queryKey: qk.artifacts.discussion(id, org, generation, version),
    queryFn: () =>
      apiClient.get<Discussion>(
        path + (version ? "?version_id=" + encodeURIComponent(version) : ""),
        { organizationId: org },
      ),
    enabled,
    retry: false,
    gcTime: 0,
    refetchInterval: 5000,
  });
  // Keep the composer mounted through a transient poll failure. Access loss clears it.
  const refused =
    query.error instanceof SessionChangedError ||
    (query.error instanceof ApiError && [401, 403, 404].includes(query.error.status));
  const discussion = refused ? undefined : query.data;
  return { query, discussion };
}

export function AppReview({
  compose,
  id,
  version,
  quote,
  clearQuote,
  close,
  threadId,
  edit,
  draft,
  refresh,
  disabled,
  savedRevision,
  toggle,
}: ReviewProps) {
  const t = useTranslations("appWorkspace");
  const errors = useTranslations("errors");
  const org = useOrgStore((s) => s.activeOrgId);
  const user = useAuthStore((s) => s.user?.id);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const path = "/apps/" + id + "/comments";
  const [reply, setReply] = useState<Comment | null>(null);
  const [form, setForm] = useState(0);
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const { query, discussion } = useAppDiscussion(id, version);
  const changed = () => {
    void query.refetch();
  };
  function session() {
    if (
      org !== useOrgStore.getState().activeOrgId ||
      generation !== useAuthStore.getState().sessionGeneration
    )
      throw new SessionChangedError();
    return { organizationId: org };
  }
  const save = useMutation({
    networkMode: "always",
    retry: false,
    mutationFn: async (
      action:
        | { type: "post"; note: Note; fromForm: boolean }
        | { type: "resolve"; comment: Comment }
        | { type: "decision"; comment: Comment; accept: boolean; current: Draft },
    ) => {
      const needsRevision =
        action.type === "decision" || (action.type === "post" && !version && !!action.note.quote);
      const revision = savedRevision && needsRevision ? await savedRevision() : draft;
      if (savedRevision && needsRevision && !revision) throw new Error(t("conflict"));
      if (action.type === "post") {
        await apiClient.post(path, { ...action.note, version_id: version }, session());
        session();
        if (action.fromForm) {
          setForm((n) => n + 1);
          setReply(null);
          clearQuote();
        }
      } else if (action.type === "resolve") {
        await apiClient.patch(
          path + "/" + action.comment.id,
          { resolved: !action.comment.resolved },
          session(),
        );
      } else {
        await apiClient.post<Draft>(
          path + "/" + action.comment.id + "/decision",
          { accept: action.accept, ...revisionOf(revision ?? action.current) },
          session(),
        );
        session();
        // The author may have typed another character during the decision.
        // Refresh through the autosave guard instead of overwriting local edits.
        refresh?.();
      }
    },
    onSuccess: changed,
    onError: (error) => toast.error(getErrorMessage(error, errors)),
  });
  const visible = discussion && discussion.access !== "hidden";
  const editor = discussion?.access === "edit";
  const canPost = editor || discussion?.access === "comment";
  const comments = discussion?.comments ?? [];
  const busy = save.isPending || !!disabled || query.isError;
  const phone = usePhoneLayout();
  const focus = useRef<HTMLDivElement>(null);
  const target = comments.find((c) => c.id === threadId);
  const targetId = target?.parent_id ?? target?.id;
  const [lastTarget, setLastTarget] = useState(targetId);
  if (lastTarget !== targetId) {
    setLastTarget(targetId);
    if (targetId) setCollapsed((ids) => ids.filter((id) => id !== targetId));
  }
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
      className="bg-background motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-2 md:motion-safe:slide-in-from-right-2 absolute inset-x-0 bottom-0 z-10 flex h-[min(60dvh,100%)] min-h-0 flex-col overflow-hidden rounded-t-2xl border shadow-xl max-md:focus-within:min-h-[min(24rem,100%)] md:static md:z-auto md:h-auto md:w-88 md:shrink-0 md:rounded-none md:border-0 md:border-s md:shadow-none"
    >
      <header className="flex items-center gap-2 border-b px-4 py-1.5 text-sm font-medium md:py-3">
        <MessageSquare className="size-4" />
        {t("comments")}
        <IconButton className="ms-auto" aria-label={t("close")} onClick={close}>
          <X />
        </IconButton>
      </header>
      {toggle && (
        <div className="bg-muted m-2 grid grid-cols-2 gap-1 rounded-xl p-1">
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
        ) : !visible || query.isError ? (
          <p role="alert">{t("requestFailed")}</p>
        ) : comments.length === 0 ? (
          <p className="text-muted-foreground py-6 text-center">{t("noComments")}</p>
        ) : (
          threads.map((c) => {
            const hidden = collapsed.includes(c.id);
            return (
              <div
                key={c.id}
                ref={c.id === targetId ? focus : undefined}
                className="border-foreground/10 data-[linked=true]:border-foreground/30 data-[linked=true]:bg-foreground/4 space-y-2 rounded-2xl border p-3 [overflow-wrap:anywhere] transition-colors"
                data-linked={c.id === targetId}
              >
                <div className="flex items-center gap-2 text-xs font-medium">
                  {c.agent_id ? (
                    <CommentAgent id={c.agent_id} />
                  ) : (
                    <EntityAvatar
                      size="xs"
                      seed={c.author_id ?? c.id}
                      name={c.author || t("anonymous")}
                      imageSrc={c.author_id ? "/api/users/avatar/" + c.author_id : undefined}
                      ariaHidden
                    />
                  )}
                  <span className="min-w-0 truncate">{c.author || t("anonymous")}</span>
                  <CommentTime value={c.created_at} />
                  {c.resolved && <Check aria-label={t("resolve")} className="size-4" />}
                  <IconButton
                    className="ms-auto"
                    aria-expanded={!hidden}
                    aria-label={t("comments")}
                    onClick={() =>
                      setCollapsed(
                        hidden ? collapsed.filter((x) => x !== c.id) : [...collapsed, c.id],
                      )
                    }
                  >
                    <ChevronDown className={hidden ? "-rotate-90" : ""} />
                  </IconButton>
                </div>
                {!hidden && (
                  <>
                    {c.quote && (
                      <blockquote className="text-muted-foreground max-h-32 overflow-y-auto border-s-2 ps-2 text-xs whitespace-pre-wrap">
                        {c.quote}
                      </blockquote>
                    )}
                    <p className="whitespace-pre-wrap">{c.body}</p>
                    {c.replacement !== null && (
                      <div className="bg-muted space-y-1 rounded-lg p-2">
                        <strong className="text-xs">{t("replacement")}</strong>
                        <p className="whitespace-pre-wrap">{c.replacement}</p>
                        {c.decision ? (
                          <p className="text-xs">{t(c.decision)}</p>
                        ) : editor && draft && refresh ? (
                          <div className="flex gap-2">
                            {[true, false].map((accept) => (
                              <Button
                                key={String(accept)}
                                disabled={busy}
                                size="sm"
                                variant={accept ? "default" : "outline"}
                                onClick={() =>
                                  save.mutate({
                                    type: "decision",
                                    comment: c,
                                    accept,
                                    current: draft,
                                  })
                                }
                              >
                                {t(accept ? "accept" : "reject")}
                              </Button>
                            ))}
                          </div>
                        ) : editor && edit ? (
                          <Button size="sm" variant="outline" onClick={edit}>
                            {t("edit")}
                          </Button>
                        ) : null}
                      </div>
                    )}
                    {c.request_id && c.author_id === user && canPost && !c.resolved && (
                      <AgentChanges
                        requestId={c.request_id}
                        note={c}
                        all={comments}
                        busy={busy}
                        post={(note) => save.mutate({ type: "post", note, fromForm: false })}
                      />
                    )}
                    {comments
                      .filter((r) => r.parent_id === c.id)
                      .map((r) => (
                        <div key={r.id} className="border-s ps-3">
                          <div className="flex items-center gap-2">
                            <strong className="min-w-0 truncate text-xs">
                              {r.author || t("anonymous")}
                            </strong>
                            <CommentTime value={r.created_at} />
                          </div>
                          <p className="whitespace-pre-wrap">{r.body}</p>
                        </div>
                      ))}
                    {canPost && (
                      <div className="flex flex-wrap gap-1">
                        {!c.resolved && (
                          <Button size="sm" variant="ghost" onClick={() => setReply(c)}>
                            <CornerDownRight />
                            {t("reply")}
                          </Button>
                        )}
                        {(editor || c.author_id === user) && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() => save.mutate({ type: "resolve", comment: c })}
                          >
                            {t(c.resolved ? "reopen" : "resolve")}
                          </Button>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            );
          })
        )}
      </div>
      {canPost && (
        <WriteComment
          key={[org, generation, id, version, form, reply?.id].join(":")}
          compose={compose}
          reply={reply}
          cancelReply={() => setReply(null)}
          quote={quote}
          clearQuote={clearQuote}
          busy={busy}
          send={(note) => save.mutate({ type: "post", note, fromForm: true })}
        />
      )}
    </aside>
  );
}
