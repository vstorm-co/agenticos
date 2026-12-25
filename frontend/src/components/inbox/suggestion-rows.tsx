"use client";

import { useState } from "react";
import Link from "next/link";
import { Check, Clock, ExternalLink, MessageSquare, MoreHorizontal } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
  useSuggestionSource,
} from "@/components/chat/suggestion-actions";
import { SuggestionPriority } from "@/components/chat/suggestion-priority";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { Badge, Button, Skeleton } from "@/components/ui";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Suggestion } from "@/lib/suggestions-api";
import styles from "./inbox-row.module.css";
import { cn, timeAgo } from "@/lib/utils";

/**
 * What waits for the person, as a mail client lists it (#2301): one row each,
 * the source's mark, the title with what it is about under it, where it came
 * from and when on the right, and the actions in the row. Urgent ones first.
 *
 * `dense` is the dashboard's briefing: one line of detail, tighter rows. In the
 * inbox the detail is one line too, and pressing it unfolds the rest: a row
 * reads at a glance, the way a mail client shows a message's first line.
 */
/** A chat with AgenticOS about one suggestion. */
export function suggestionChatUrl(id: string): string {
  return `/chat?new=inbox-${id}&discuss=${id}&answerer=agenticos`;
}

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
  const phone = usePhoneLayout();
  const t = useTranslations("chat.suggestions");
  const tInbox = useTranslations("inbox");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { sourceOf, isLoading: sourceLoading } = useSuggestionSource();
  const { take, notNow, dialog } = useSuggestionActions(null);
  const [unfolded, setUnfolded] = useState<ReadonlySet<string>>(new Set());
  const unfold = (id: string) =>
    setUnfolded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <>
      <ul aria-label={t("label")} className={cn("divide-border divide-y", className)}>
        {urgentFirst(items).map((suggestion) => {
          const tableId = suggestion.payload.table_id;
          const tableUrl =
            typeof tableId === "string" && /^[0-9a-f-]{36}$/i.test(tableId)
              ? `/tables/${tableId}`
              : null;
          const url =
            tableUrl ?? (suggestion.kind === "finding" ? findingUrl(suggestion.payload.url) : null);
          const workingChat = suggestion.payload.conversation_id;
          const workingChatUrl =
            suggestion.kind === "finding" &&
            typeof workingChat === "string" &&
            /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(workingChat)
              ? `/chat?id=${encodeURIComponent(workingChat)}`
              : null;
          const server = sourceOf(suggestion);
          const source = server?.name ?? tInbox(`source.${suggestion.kind}`);
          const waitingSource =
            !server &&
            sourceLoading &&
            suggestion.kind === "finding" &&
            typeof suggestion.payload.server === "string";
          return (
            <li
              key={suggestion.id}
              id={`suggestion-${suggestion.id}`}
              aria-label={suggestion.title}
              className={cn(
                dense
                  ? "hover:bg-muted/40 grid grid-cols-[2rem_minmax(0,1fr)] items-center gap-x-3 gap-y-2 px-1 py-2.5 transition-colors @[48rem]/widget:grid-cols-[2rem_minmax(0,1fr)_auto]"
                  : styles.row,
              )}
            >
              <SuggestionMark
                suggestion={suggestion}
                className={cn("bg-muted shadow-none", !dense && styles.mark)}
              />
              <div className="min-w-0 flex-1">
                <div className="flex min-w-0 flex-wrap items-baseline gap-2">
                  <p
                    className={cn(
                      "min-w-0",
                      dense ? "text-sm font-medium" : styles.title,
                      dense ? "truncate" : "text-pretty",
                    )}
                  >
                    {url ? (
                      <Link
                        href={url}
                        target={tableUrl ? undefined : "_blank"}
                        rel={tableUrl ? undefined : "noopener noreferrer"}
                        className="underline-offset-4 hover:underline"
                      >
                        {suggestion.title}
                        {/* The arrow says the link leaves the console; a table row does not. */}
                        {tableUrl ? null : (
                          <ExternalLink
                            className="text-muted-foreground ml-1.5 inline size-3"
                            aria-hidden
                          />
                        )}
                      </Link>
                    ) : (
                      suggestion.title
                    )}
                  </p>
                  {suggestion.outcome_status === "acknowledged" && (
                    <Badge variant="secondary" className="shrink-0 px-2 text-[11px]">
                      {t("acknowledged")}
                    </Badge>
                  )}
                  {suggestion.urgent && <SuggestionPriority />}
                </div>
                <span
                  className={dense ? "text-muted-foreground mt-1 block text-xs" : styles.metadata}
                >
                  {waitingSource ? (
                    <Skeleton aria-hidden className="h-4 w-32" />
                  ) : (
                    tInbox("sourceAt", {
                      source,
                      when: timeAgo(suggestion.created_at, tTime, locale),
                    })
                  )}
                </span>
                {showDetails &&
                  suggestion.detail &&
                  (dense ? (
                    <p className="text-muted-foreground mt-1 line-clamp-1 max-w-3xl text-sm leading-relaxed @[48rem]/widget:col-span-2">
                      {suggestion.detail}
                    </p>
                  ) : (
                    <button
                      type="button"
                      aria-expanded={unfolded.has(suggestion.id)}
                      onClick={() => unfold(suggestion.id)}
                      className={cn(
                        styles.detail,
                        "phone-press hover:text-foreground focus-visible:ring-ring block rounded-sm text-left focus-visible:ring-2 focus-visible:outline-none max-md:rounded-lg",
                        // A phone has the width for less, so it keeps two lines (#3959 round 3).
                        !unfolded.has(suggestion.id) && "line-clamp-1 max-sm:line-clamp-2",
                      )}
                    >
                      {suggestion.detail}
                    </button>
                  ))}
              </div>
              <div
                className={cn(
                  styles.controls,
                  dense
                    ? "col-start-2 mt-0.5 flex flex-wrap items-center gap-1.5 @[48rem]/widget:col-start-3 @[48rem]/widget:row-start-1 @[48rem]/widget:self-center"
                    : styles.actions,
                )}
              >
                {dense ? (
                  <>
                    {workingChatUrl && (
                      <Button asChild size="sm" variant="secondary" className="touch-hit h-9">
                        <Link href={workingChatUrl}>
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
                  </>
                ) : (
                  <>
                    <Button
                      asChild
                      size="sm"
                      variant={phone ? "secondary" : "ghost"}
                      className="touch-hit h-9 max-md:min-h-11 max-md:max-w-full max-md:rounded-full"
                    >
                      <Link href={(phone && workingChatUrl) || suggestionChatUrl(suggestion.id)}>
                        <MessageSquare className="size-3.5" aria-hidden />
                        <span className="truncate">
                          {phone && workingChatUrl ? tInbox("openWorkingChat") : tInbox("discuss")}
                        </span>
                      </Link>
                    </Button>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="text-muted-foreground touch-hit size-9"
                          aria-label={tInbox("moreActions", { title: suggestion.title })}
                        >
                          <MoreHorizontal className="size-4" aria-hidden />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        {workingChatUrl && (
                          <DropdownMenuItem asChild>
                            <Link href={phone ? suggestionChatUrl(suggestion.id) : workingChatUrl}>
                              {phone ? tInbox("discuss") : tInbox("openWorkingChat")}
                            </Link>
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuItem onSelect={() => take(suggestion)}>
                          {suggestion.kind === "finding" && (
                            <Check className="size-4" aria-hidden />
                          )}
                          {t(`take.${suggestion.kind}`)}
                        </DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => notNow(suggestion)}>
                          <Clock className="size-3.5" aria-hidden />
                          {t("notNow")}
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {dialog}
    </>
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
