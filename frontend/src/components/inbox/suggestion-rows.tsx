"use client";

import Link from "next/link";
import { Check, Clock, ExternalLink, MessageSquare } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
  useSuggestionSource,
} from "@/components/chat/suggestion-actions";
import { SuggestionPriority } from "@/components/chat/suggestion-priority";
import { AgentFace } from "@/components/dashboard/agent-face";
import { Badge, Button, Skeleton } from "@/components/ui";
import { RowActions } from "@/components/ui/row-actions";
import type { Suggestion } from "@/lib/suggestions-api";
import { cn, timeAgo } from "@/lib/utils";

import { InboxEntry, useEntry } from "./inbox-entry";

/** A chat with AgenticOS about one suggestion. */
export function suggestionChatUrl(id: string): string {
  return `/chat?new=inbox-${id}&discuss=${id}&answerer=agenticos`;
}

/** Where a suggestion leads: its table or the page it was found on, and the chat that works on it. */
function linksOf(suggestion: Suggestion) {
  const { table_id: table, url, conversation_id: chat } = suggestion.payload;
  const tableUrl =
    typeof table === "string" && /^[0-9a-f-]{36}$/i.test(table) ? `/tables/${table}` : null;
  const finding = suggestion.kind === "finding";
  return {
    tableUrl,
    url: tableUrl ?? (finding ? findingUrl(url) : null),
    chatUrl:
      finding &&
      typeof chat === "string" &&
      /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(chat)
        ? `/chat?id=${encodeURIComponent(chat)}`
        : null,
  };
}

/** The title, as the link to what it is about where there is one. */
function SuggestionTitle({ suggestion }: { suggestion: Suggestion }) {
  const { url, tableUrl } = linksOf(suggestion);
  if (!url) return suggestion.title;
  return (
    <Link
      href={url}
      target={tableUrl ? undefined : "_blank"}
      rel={tableUrl ? undefined : "noopener noreferrer"}
      className="underline-offset-4 hover:underline"
    >
      {suggestion.title}
      {/* The arrow says the link leaves the console; a table row does not. */}
      {tableUrl ? null : (
        <ExternalLink className="text-muted-foreground ml-1.5 inline size-3" aria-hidden />
      )}
    </Link>
  );
}

/** Which service or routine it came from, and when. */
function SuggestionSource({ suggestion }: { suggestion: Suggestion }) {
  const t = useTranslations("inbox");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { sourceOf, isLoading } = useSuggestionSource();
  const server = sourceOf(suggestion);
  if (
    !server &&
    isLoading &&
    suggestion.kind === "finding" &&
    typeof suggestion.payload.server === "string"
  )
    return <Skeleton aria-hidden className="h-4 w-32" />;
  return t("sourceAt", {
    source: server?.name ?? t(`source.${suggestion.kind}`),
    when: timeAgo(suggestion.created_at, tTime, locale),
  });
}

function SuggestionBadges({ suggestion }: { suggestion: Suggestion }) {
  const t = useTranslations("chat.suggestions");
  return (
    <>
      {suggestion.outcome_status === "acknowledged" && (
        <Badge variant="secondary" className="shrink-0 px-2 py-0 text-xs">
          {t("acknowledged")}
        </Badge>
      )}
      {suggestion.urgent && <SuggestionPriority />}
    </>
  );
}

interface SuggestionAnswers {
  take: (suggestion: Suggestion) => void;
  notNow: (suggestion: Suggestion) => void;
}

/**
 * What waits for the person, as a mail client lists it (#2301): one row each,
 * urgent ones first. In the inbox each is an entry like any other there;
 * `dense` is the dashboard's briefing, with tighter rows.
 */
export function SuggestionRows({
  items,
  dense = false,
  showDetails = true,
  className,
}: {
  items: Suggestion[];
  dense?: boolean;
  showDetails?: boolean;
  className?: string;
}) {
  const t = useTranslations("chat.suggestions");
  const { take, notNow, dialog } = useSuggestionActions(null);
  const answers: SuggestionAnswers = {
    take: (suggestion) => void take(suggestion),
    notNow: (suggestion) => void notNow(suggestion),
  };
  return (
    <>
      <ul aria-label={t("label")} className={cn(dense && "list-rows", className)}>
        {urgentFirst(items).map((suggestion) =>
          dense ? (
            <DenseRow
              key={suggestion.id}
              suggestion={suggestion}
              showDetails={showDetails}
              {...answers}
            />
          ) : (
            <SuggestionEntry key={suggestion.id} suggestion={suggestion} {...answers} />
          ),
        )}
      </ul>
      {dialog}
    </>
  );
}

function SuggestionEntry({
  suggestion,
  take,
  notNow,
}: { suggestion: Suggestion } & SuggestionAnswers) {
  const t = useTranslations("chat.suggestions");
  const tInbox = useTranslations("inbox");
  const { url, chatUrl } = linksOf(suggestion);
  const discuss = suggestionChatUrl(suggestion.id);
  return (
    <InboxEntry
      id={`suggestion-${suggestion.id}`}
      aria-label={suggestion.title}
      mark={
        suggestion.agent_id ? (
          <AgentFace agentId={suggestion.agent_id} className="size-9" />
        ) : (
          <SuggestionMark
            suggestion={suggestion}
            className="bg-muted size-9 rounded-full shadow-none"
          />
        )
      }
      title={suggestion.title}
      source={<SuggestionSource suggestion={suggestion} />}
      badge={<SuggestionBadges suggestion={suggestion} />}
      fact={suggestion.detail}
      entry={useEntry(suggestion.id)}
      actions={
        <>
          <Button asChild size="sm" variant="secondary">
            <Link href={chatUrl ?? discuss}>{tInbox(chatUrl ? "card.open" : "card.discuss")}</Link>
          </Button>
          <Button type="button" size="sm" variant="secondary" onClick={() => take(suggestion)}>
            {t(`take.${suggestion.kind}`)}
          </Button>
        </>
      }
      more={
        <RowActions
          name={suggestion.title}
          actions={[
            chatUrl !== null && {
              key: "discuss",
              label: tInbox("discuss"),
              icon: MessageSquare,
              href: discuss,
            },
            {
              key: "later",
              label: t("notNow"),
              icon: Clock,
              onSelect: () => notNow(suggestion),
            },
          ]}
        />
      }
    >
      {(url || suggestion.detail) && (
        <>
          {url && (
            <p>
              <SuggestionTitle suggestion={suggestion} />
            </p>
          )}
          {suggestion.detail && <p className="whitespace-pre-wrap">{suggestion.detail}</p>}
        </>
      )}
    </InboxEntry>
  );
}

function DenseRow({
  suggestion,
  showDetails,
  take,
  notNow,
}: { suggestion: Suggestion; showDetails: boolean } & SuggestionAnswers) {
  const t = useTranslations("chat.suggestions");
  const tInbox = useTranslations("inbox");
  const { chatUrl } = linksOf(suggestion);
  return (
    <li
      id={`suggestion-${suggestion.id}`}
      aria-label={suggestion.title}
      className="list-row grid grid-cols-[2rem_minmax(0,1fr)] items-center gap-x-3 gap-y-2 py-3 @[48rem]/widget:grid-cols-[2rem_minmax(0,1fr)_auto]"
    >
      <SuggestionMark suggestion={suggestion} className="bg-muted shadow-none" />
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 flex-wrap items-baseline gap-2">
          <p className="min-w-0 truncate text-sm font-medium">
            <SuggestionTitle suggestion={suggestion} />
          </p>
          <SuggestionBadges suggestion={suggestion} />
        </div>
        <span className="text-muted-foreground mt-1 block text-xs">
          <SuggestionSource suggestion={suggestion} />
        </span>
        {showDetails && suggestion.detail && (
          <p className="text-muted-foreground mt-1 line-clamp-1 max-w-3xl text-sm leading-relaxed">
            {suggestion.detail}
          </p>
        )}
      </div>
      <div className="col-start-2 mt-0.5 flex flex-wrap items-center gap-2 @[48rem]/widget:col-start-3 @[48rem]/widget:row-start-1 @[48rem]/widget:self-center">
        {chatUrl && (
          <Button asChild size="sm" variant="secondary" className="touch-hit h-9">
            <Link href={chatUrl}>
              <MessageSquare className="size-3.5" aria-hidden />
              {tInbox("openWorkingChat")}
            </Link>
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          variant="secondary"
          className="touch-hit h-9"
          onClick={() => take(suggestion)}
        >
          {suggestion.kind === "finding" && <Check className="size-3.5" aria-hidden />}
          {t(`take.${suggestion.kind}`)}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="text-muted-foreground touch-hit h-9"
          onClick={() => notNow(suggestion)}
        >
          <Clock className="size-3.5" aria-hidden />
          {t("notNow")}
        </Button>
      </div>
    </li>
  );
}

/** Findings carry external data; only web URLs without embedded credentials are links. */
function findingUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password
      ? url.href
      : null;
  } catch {
    return null;
  }
}
