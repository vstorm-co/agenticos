"use client";

import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { SuggestionPriority } from "./suggestion-priority";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { ROUTES } from "@/lib/constants";
import { suggestionChatPrompt } from "@/lib/suggestion-chat-prompt";
import { cn, timeAgo } from "@/lib/utils";
import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
  useSuggestionSource,
} from "./suggestion-actions";

/** How many of each queue the composer offers; the Inbox page lists the rest. */
const PREVIEW_LIMIT = 3;

/**
 * What the start of a chat has waiting: approvals first, since a run is stopped
 * on them, then the platform's suggestions, the one that cannot wait first.
 */
function useHomeInbox() {
  const suggested = useSuggestions();
  const pending = usePendingApprovals();
  const steps = pending.steps.slice(0, PREVIEW_LIMIT);
  const tools = pending.tools.slice(0, PREVIEW_LIMIT);
  const suggestions = urgentFirst(
    suggested.suggestions.toSorted((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)),
  ).slice(0, PREVIEW_LIMIT);
  return {
    suggested,
    pending,
    steps,
    tools,
    suggestions,
    count: steps.length + tools.length + suggestions.length,
  };
}

interface Entry {
  key: string;
  mark: ReactNode;
  from: ReactNode;
  title: ReactNode;
  actions: ReactNode;
}

/**
 * The Inbox inside the composer on a new chat (#3959): one thing at a time,
 * swiped or scrolled sideways, each decided where it stands. It belongs to the
 * start of a chat only - the page stops drawing it once a message is sent - and
 * on a phone it steps aside while the keyboard is up (`data-typing`).
 *
 * An approval opens where its arguments are shown: approving a tool by its name
 * alone is a rubber stamp, and a line in the composer has no room for them.
 */
export function ChatHomeInbox({
  agentId,
  onDiscuss,
}: {
  agentId: string | null;
  onDiscuss: (prompt: string) => void;
}) {
  const { suggested, pending, steps, tools, suggestions, count } = useHomeInbox();
  const t = useTranslations("chat.homeInbox");
  const ts = useTranslations("chat.suggestions");
  const common = useTranslations("common");
  const inbox = useTranslations("inbox");
  const nav = useTranslations("nav");
  const draft = useTranslations("inbox.chatDraft");
  const runs = useTranslations("pages.runs");
  const review = useTranslations("dashboard.widgets.approvals");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const action = useActionPhrase();
  const { sourceOf } = useSuggestionSource();
  const { take, notNow, dialog } = useSuggestionActions(agentId);
  const [position, setPosition] = useState(0);
  const trackRef = useRef<HTMLUListElement>(null);
  const failed = suggested.error || pending.error;
  if (!count && !failed) return dialog;

  const shield = <ShieldCheck className="text-warning size-4" aria-hidden />;
  const reviewLink = (href: string) => (
    <Button asChild size="sm" className="h-8 rounded-full">
      <Link href={href}>{review("review")}</Link>
    </Button>
  );
  const entries: Entry[] = [
    ...steps.map((step) => ({
      key: `step-${step.id}`,
      mark: shield,
      from: step.workflow_name,
      title: step.title,
      actions: reviewLink(ROUTES.INBOX),
    })),
    ...tools.map((request) => {
      const actor = request.subagent_name ?? request.agent_name ?? runs("anAgent");
      const detail = action(request.tool_id);
      return {
        key: `tool-${request.id}`,
        mark: shield,
        from: actor,
        title: detail.charAt(0).toUpperCase() + detail.slice(1),
        actions: reviewLink(
          pending.decidesAll
            ? `${ROUTES.RUNS}?tab=approvals&run=${encodeURIComponent(request.run_id)}`
            : ROUTES.INBOX,
        ),
      };
    }),
    ...suggestions.map((item) => ({
      key: item.id,
      mark: <SuggestionMark suggestion={item} className="size-5 rounded-md [&>svg]:size-3.5" />,
      from: (
        <>
          {sourceOf(item)?.name ?? inbox(`source.${item.kind}`)}{" "}
          <span className="text-muted-foreground font-normal">
            · <time dateTime={item.created_at}>{timeAgo(item.created_at, tTime, locale)}</time>
          </span>
        </>
      ),
      // The title asks about it in this chat, as the Inbox's own rows do.
      title: (
        <button
          type="button"
          className="hover:text-foreground/80 max-w-full truncate text-start"
          onClick={() => onDiscuss(suggestionChatPrompt(item, draft))}
        >
          {item.urgent && <SuggestionPriority className="me-1.5 align-middle" />}
          {item.title}
        </button>
      ),
      actions: (
        <>
          <Button
            type="button"
            size="sm"
            className="h-8 rounded-full"
            onClick={() => void take(item)}
          >
            {ts(`take.${item.kind}`)}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-8 rounded-full"
            onClick={() => void notNow(item)}
          >
            {ts("notNow")}
          </Button>
        </>
      ),
    })),
  ];
  const shown = Math.min(position, Math.max(entries.length - 1, 0));
  // A mouse has no swipe: the arrows turn the track a whole item at a time.
  const turn = (step: 1 | -1) => {
    const track = trackRef.current;
    if (!track) return;
    const rtl = getComputedStyle(track).direction === "rtl";
    track.scrollBy({ left: step * (rtl ? -1 : 1) * track.clientWidth });
  };
  const arrow =
    "text-muted-foreground hover:text-foreground hover:bg-muted flex size-6 items-center justify-center rounded-full opacity-0 transition-opacity group-hover/inbox:opacity-100 focus-visible:opacity-100 disabled:pointer-events-none disabled:group-hover/inbox:opacity-40 touch:hidden";

  return (
    <section data-chat-home-inbox aria-label={nav("inbox")} aria-busy={suggested.isLoading}>
      <div className="chat-home-inbox-body">
        {failed && (
          <div
            className="text-muted-foreground flex flex-wrap items-center gap-2 px-1 pb-2 text-xs"
            role="status"
          >
            <p>{t(count ? "refreshFailed" : "failed")}</p>
            <button
              type="button"
              className="text-foreground touch:min-h-11 underline"
              onClick={() => {
                void suggested.refetch();
                void pending.refetch();
              }}
            >
              {common("retry")}
            </button>
          </div>
        )}
        {entries.length > 0 && (
          <div className="group/inbox relative">
            <ul
              ref={trackRef}
              className="chat-home-inbox-track"
              onScroll={(event) => {
                const track = event.currentTarget;
                setPosition(Math.round(Math.abs(track.scrollLeft) / track.clientWidth));
              }}
            >
              {entries.map((entry, index) => (
                <li
                  key={entry.key}
                  aria-label={t("position", { index: index + 1, total: entries.length })}
                  className="min-w-0 px-1"
                >
                  <p
                    className={cn(
                      "flex h-6 min-w-0 items-center gap-2 text-xs font-medium",
                      entries.length > 1 ? "touch:pe-12 pe-24" : "pe-1",
                    )}
                  >
                    <span className="flex size-5 shrink-0 items-center justify-center">
                      {entry.mark}
                    </span>
                    <span className="truncate">{entry.from}</span>
                  </p>
                  <div className="mt-1.5 truncate text-sm font-medium">{entry.title}</div>
                  <div className="mt-2.5 flex items-center gap-2">{entry.actions}</div>
                </li>
              ))}
            </ul>
            {entries.length > 1 && (
              <div className="absolute end-0 top-0 flex h-6 items-center gap-0.5">
                <button
                  type="button"
                  aria-label={t("previous")}
                  title={t("previous")}
                  disabled={shown === 0}
                  onClick={() => turn(-1)}
                  className={arrow}
                >
                  <ChevronLeft className="size-3.5 rtl:rotate-180" aria-hidden />
                </button>
                <span aria-hidden className="text-muted-foreground px-0.5 text-xs tabular-nums">
                  {t("counter", { index: shown + 1, total: entries.length })}
                </span>
                <button
                  type="button"
                  aria-label={t("next")}
                  title={t("next")}
                  disabled={shown === entries.length - 1}
                  onClick={() => turn(1)}
                  className={arrow}
                >
                  <ChevronRight className="size-3.5 rtl:rotate-180" aria-hidden />
                </button>
              </div>
            )}
          </div>
        )}
      </div>
      {dialog}
    </section>
  );
}
