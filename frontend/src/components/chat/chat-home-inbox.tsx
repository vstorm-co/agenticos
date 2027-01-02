"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, RefreshCw, ShieldCheck, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { SetupAction, useSetupLaterLabel, useSetupSteps } from "@/components/inbox/setup-steps";
import { Button, Skeleton } from "@/components/ui";
import { SuggestionPriority } from "./suggestion-priority";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { ROUTES } from "@/lib/constants";
import { prefersReducedMotion } from "@/lib/motion";
import { suggestionChatPrompt } from "@/lib/suggestion-chat-prompt";
import { timeAgo } from "@/lib/utils";
import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
  useSuggestionSource,
} from "./suggestion-actions";

/** How many of each queue the composer offers; the Inbox page lists the rest. */
const PREVIEW_LIMIT = 3;

/** How long one thing stays before the next takes its place. */
export const TURN_MS = 6000;

/**
 * What the start of a chat has waiting: approvals first, since a run is stopped
 * on them, then the platform's suggestions, the one that cannot wait first, then
 * the next setup step. A missing model and a first task are left to the Inbox:
 * this page already asks for the one and offers the other.
 */
function useHomeInbox() {
  const suggested = useSuggestions();
  const pending = usePendingApprovals();
  const steps = pending.steps.slice(0, PREVIEW_LIMIT);
  const tools = pending.tools.slice(0, PREVIEW_LIMIT);
  const suggestions = urgentFirst(
    suggested.suggestions.toSorted((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)),
  ).slice(0, PREVIEW_LIMIT);
  const setup = useSetupSteps()
    .filter((step) => step.id !== "model" && step.id !== "task")
    .slice(0, 1);
  return {
    suggested,
    pending,
    steps,
    tools,
    suggestions,
    setup,
    count: steps.length + tools.length + suggestions.length + setup.length,
  };
}

interface Entry {
  key: string;
  mark: ReactNode;
  /** Who or what it is from, and when: the line under the title. */
  from: string;
  title: ReactNode;
  actions: ReactNode;
}

/**
 * The Inbox on a new chat (#3959): one row over the text,
 * one thing at a time, swiped or scrolled sideways and decided where it stands. It belongs to the
 * start of a chat only - the page stops drawing it once a message is sent - and
 * on a phone it steps aside while the keyboard is up (`data-typing`).
 *
 * The line keeps its height while the queues load (a skeleton) and when they are
 * empty (the page reserves it, `data-empty`), so the greeting and the composer
 * never move when something arrives.
 *
 * It turns to the next one by itself until the person turns it, which leaves it to
 * them; under a pointer or the keyboard it waits, so no button changes as it is pressed.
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
  const { suggested, pending, steps, tools, suggestions, setup, count } = useHomeInbox();
  const t = useTranslations("chat.homeInbox");
  const ts = useTranslations("chat.suggestions");
  const common = useTranslations("common");
  const inbox = useTranslations("inbox");
  const nav = useTranslations("nav");
  const draft = useTranslations("inbox.chatDraft");
  const runs = useTranslations("pages.runs");
  const later = useSetupLaterLabel();
  const review = useTranslations("dashboard.widgets.approvals");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const action = useActionPhrase();
  const { sourceOf } = useSuggestionSource();
  const { take, notNow, dialog } = useSuggestionActions(agentId);
  const [position, setPosition] = useState(0);
  const trackRef = useRef<HTMLUListElement>(null);
  const [turned, setTurned] = useState(false);
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (turned || held || count < 2 || prefersReducedMotion()) return;
    const timer = setInterval(() => {
      const track = trackRef.current;
      if (!track || document.hidden) return;
      const next = position + 1 < count ? position + 1 : 0;
      const rtl = getComputedStyle(track).direction === "rtl";
      track.scrollTo({ left: next * (rtl ? -1 : 1) * track.clientWidth });
    }, TURN_MS);
    return () => clearInterval(timer);
  }, [turned, held, count, position]);
  const failed = suggested.error || pending.error;
  const loading = suggested.isLoading || pending.isLoading;

  // Drawn once both queues are in: approvals arriving late would go in front of the
  // item on screen, and the track stays with that item instead of the first.
  if ((loading || !count) && !failed)
    return (
      <>
        {loading ? <ChatHomeInboxSkeleton /> : <ChatHomeInboxReserve />}
        {dialog}
      </>
    );

  const shield = <ShieldCheck className="text-warning size-4" aria-hidden />;
  const reviewLink = (href: string) => (
    <Button asChild size="sm" className="rounded-full font-semibold">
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
      const detail = action(request.tool_id);
      return {
        key: `tool-${request.id}`,
        mark: shield,
        from: request.subagent_name ?? request.agent_name ?? runs("anAgent"),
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
      from: `${sourceOf(item)?.name ?? inbox(`source.${item.kind}`)} · ${timeAgo(item.created_at, tTime, locale)}`,
      // The title asks about it in this chat, as the Inbox's own rows do.
      title: (
        <button
          type="button"
          className="phone-press hover:text-foreground/80 flex max-w-full min-w-0 items-center text-start max-md:rounded-lg"
          onClick={() => onDiscuss(suggestionChatPrompt(item, draft))}
        >
          {item.urgent && (
            <>
              <SuggestionPriority className="me-1.5 max-sm:hidden" />
              <span
                data-urgent-dot
                className="bg-warning me-2 size-1.5 shrink-0 rounded-full sm:hidden"
                aria-hidden
              />
            </>
          )}
          <span className="truncate">{item.title}</span>
        </button>
      ),
      actions: (
        <>
          <Button
            type="button"
            size="sm"
            className="rounded-full font-semibold"
            onClick={() => void take(item)}
          >
            {ts(`take.${item.kind}`)}
          </Button>
          {/* A phone's line keeps the title readable: Not now is in the Inbox. */}
          <Button
            type="button"
            size="icon"
            variant="ghost"
            aria-label={ts("notNow")}
            title={ts("notNow")}
            className="text-muted-foreground size-7 rounded-full !px-0 max-sm:hidden"
            onClick={() => void notNow(item)}
          >
            <X className="size-4" aria-hidden />
          </Button>
        </>
      ),
    })),
    ...setup.map((step) => ({
      key: `setup-${step.id}`,
      mark: <step.icon className="size-4" aria-hidden />,
      from: inbox("setup.label"),
      title: step.title,
      actions: (
        <>
          <SetupAction step={step} size="sm" className="rounded-full font-semibold" />
          <Button
            type="button"
            size="icon"
            variant="ghost"
            aria-label={later}
            title={later}
            className="text-muted-foreground size-7 rounded-full !px-0 max-sm:hidden"
            onClick={step.later}
          >
            <X className="size-4" aria-hidden />
          </Button>
        </>
      ),
    })),
  ];
  const shown = Math.min(position, Math.max(entries.length - 1, 0));
  // A mouse has no swipe: the arrows turn the track a whole item at a time.
  const turn = (step: 1 | -1) => {
    setTurned(true);
    const track = trackRef.current;
    if (!track) return;
    const rtl = getComputedStyle(track).direction === "rtl";
    track.scrollBy({ left: step * (rtl ? -1 : 1) * track.clientWidth });
  };
  const retry = () => {
    void suggested.refetch();
    void pending.refetch();
  };
  const arrow =
    "text-muted-foreground hover:text-foreground hover:bg-muted flex size-6 items-center justify-center rounded-full opacity-0 transition-opacity group-hover/inbox:opacity-100 focus-visible:opacity-100 disabled:pointer-events-none disabled:group-hover/inbox:opacity-40 touch:hidden";

  return (
    <section
      data-chat-home-inbox
      // On a phone, one row holds this line or the starters: setup alone gives way to them.
      data-setup-only={!failed && count === setup.length ? "" : undefined}
      data-no-edge-swipe
      aria-label={nav("inbox")}
      aria-busy={loading}
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      {failed && !count ? (
        <div
          className="text-muted-foreground flex h-12 items-center gap-2 px-1 text-xs"
          role="status"
        >
          <p className="truncate">{t("failed")}</p>
          <button
            type="button"
            className="text-foreground touch:min-h-11 shrink-0 underline"
            onClick={retry}
          >
            {common("retry")}
          </button>
        </div>
      ) : (
        <div className="group/inbox flex items-center gap-1">
          {/* Only the words are swiped. The mark and the buttons keep their places
              and change over, each pile as wide as its widest so nothing shifts. */}
          <div
            aria-hidden
            className="chat-home-inbox-pile bg-background ms-1 size-8 shrink-0 rounded-lg"
          >
            {entries.map((entry, index) => (
              <span
                key={entry.key}
                inert={index !== shown}
                className="flex items-center justify-center"
              >
                {entry.mark}
              </span>
            ))}
          </div>
          <ul
            ref={trackRef}
            className="chat-home-inbox-track min-w-0 flex-1"
            onWheel={() => setTurned(true)}
            onTouchMove={() => setTurned(true)}
            onScroll={(event) => {
              const track = event.currentTarget;
              if (!track.clientWidth) return;
              // WebKit can report elastic overscroll past the first item.
              const rtl = getComputedStyle(track).direction === "rtl";
              const page = Math.round(
                (rtl ? -track.scrollLeft : track.scrollLeft) / track.clientWidth,
              );
              setPosition(Math.max(0, Math.min(page, entries.length - 1)));
            }}
          >
            {entries.map((entry, index) => (
              <li
                key={entry.key}
                aria-label={t("position", { index: index + 1, total: entries.length })}
                className="flex h-12 min-w-0 flex-col justify-center px-3 text-sm"
              >
                <div className="truncate font-medium">{entry.title}</div>
                <p className="text-muted-foreground truncate text-xs">{entry.from}</p>
              </li>
            ))}
          </ul>
          <div className="chat-home-inbox-pile shrink-0">
            {entries.map((entry, index) => (
              <div
                key={entry.key}
                inert={index !== shown}
                className="flex items-center justify-end gap-2 [&_a,&_button]:h-8 [&_a,&_button]:px-3 [&_a,&_button]:text-xs"
              >
                {entry.actions}
              </div>
            ))}
          </div>
          {/* What is shown was loaded earlier: say so where it is, and retry. */}
          {failed && (
            <button
              type="button"
              aria-label={`${t("refreshFailed")} ${common("retry")}`}
              title={t("refreshFailed")}
              onClick={retry}
              className="text-warning hover:bg-muted flex size-6 shrink-0 items-center justify-center rounded-full"
            >
              <RefreshCw className="size-3.5" aria-hidden />
            </button>
          )}
          {entries.length > 1 && (
            <div className="flex h-6 shrink-0 items-center gap-0.5">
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
      {dialog}
    </section>
  );
}

/** The line while what is waiting - or whether the person shows it at all - loads. */
export function ChatHomeInboxSkeleton() {
  const nav = useTranslations("nav");
  return (
    <section data-chat-home-inbox aria-label={nav("inbox")} aria-busy>
      <div className="flex h-12 items-center gap-3 px-1" aria-hidden>
        <Skeleton className="size-8 rounded-lg" />
        <Skeleton className="h-3.5 max-w-64 flex-1" />
        <Skeleton className="ms-auto h-7 w-16 rounded-full" />
      </div>
    </section>
  );
}

/**
 * Nothing waiting, or the Inbox turned off: no line, but its height stays
 * above the box (`data-empty` in chat-layout.css) so the composer is where
 * it would be with one.
 */
export function ChatHomeInboxReserve() {
  return <section data-chat-home-inbox data-empty aria-hidden />;
}
