"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { NotificationGlyph } from "@/components/layout/notification-glyph";
import { useHeldAnswer } from "@/components/runs/held-answer";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { dismissContentReport } from "@/lib/moderation-api";
import { isInAppPath } from "@/lib/notification-link";
import { stackNews, type NotificationStack } from "@/lib/notification-stacks";
import { notificationSummary } from "@/lib/notification-summary";
import { dismissNotification, type Notification } from "@/lib/notifications-api";
import { settleOutcome } from "@/lib/outcomes-api";
import { qk } from "@/lib/query-keys";
import { cn, timeAgo } from "@/lib/utils";

import { InboxEntry, useEntry } from "./inbox-entry";
import styles from "./notification-rows.module.css";

/** The step each kind of matter asks for; one this console does not know yet is opened. */
const STEPS: Record<string, string> = {
  budget_exceeded: "raise",
  capability_requested: "review",
  artifact_share_requested: "review",
  content_reported: "review",
  table_cells_review: "review",
  memory_deadline_change: "review",
  mcp_server_down: "reconnect",
  eval_suite_failed: "review",
  workflow_log_alert: "logs",
  background_task_paused: "resume",
};
const TITLES = new Set([
  ...Object.keys(STEPS),
  "run_failed",
  "ingestion_failed",
  "channel_binding_requested",
]);

/** A notification in the reader's own words. */
function useSummary() {
  const t = useTranslations("notifications");
  const tStop = useTranslations("improvement.stop");
  const locale = useLocale();
  return (item: Notification) => notificationSummary(item, t, tStop, locale);
}

function useWhen() {
  const t = useTranslations("time");
  const locale = useLocale();
  return (item: Notification) => timeAgo(item.created_at, t, locale);
}

/** Where the page a notification points at is another document, it keeps the plain link. */
function To({
  href,
  children,
  ...link
}: {
  href: string;
  className?: string;
  onClick?: () => void;
  children: ReactNode;
}) {
  return isInAppPath(href) ? (
    <Link href={href} prefetch={false} {...link}>
      {children}
    </Link>
  ) : (
    <a href={href} {...link}>
      {children}
    </a>
  );
}

/** Answer the request a notification is about, or put away what it said. */
async function settle(item: Notification, approved: boolean): Promise<void> {
  const { request_id: request } = item;
  const page = item.context_url?.match(/^\/apps\/([0-9a-f-]{36})/)?.[1];
  if (request && item.event_type === "channel_binding_requested") {
    const answer = approved ? "approve" : "decline";
    await apiClient.post(`/channels/binding-requests/${request}/${answer}`, {});
  } else if (request && item.event_type === "content_reported") await dismissContentReport(request);
  else if (request && page && item.event_type === "artifact_share_requested")
    await apiClient.post(`/apps/${page}/share-requests/${request}/decline`);
  else if (item.outcome_id) await settleOutcome(item.outcome_id, "resolve", "inbox");
  else await dismissNotification(item.id);
}

function useSettle() {
  const client = useQueryClient();
  const tErrors = useTranslations("errors");
  return useMutation({
    mutationFn: ({ item, approved }: { item: Notification; approved: boolean }) =>
      settle(item, approved),
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
    onSettled: () =>
      Promise.all(
        [qk.notifications.all(), qk.outcomes.all(), qk.channelBots.list(), qk.exposures.all()].map(
          (queryKey) => client.invalidateQueries({ queryKey }),
        ),
      ),
  });
}

/** Notifications that ask for something, as entries like any other that waits. */
export function WaitingNotifications({
  items,
  onRead,
}: {
  items: readonly Notification[];
  onRead: (id: string) => Promise<void>;
}) {
  return (
    <ul>
      {items.map((item) => (
        <WaitingEntry
          key={item.id}
          item={item}
          onRead={() => void onRead(item.id).catch(() => {})}
        />
      ))}
    </ul>
  );
}

function WaitingEntry({ item, onRead }: { item: Notification; onRead: () => void }) {
  const t = useTranslations("inbox");
  const summary = useSummary()(item);
  const when = useWhen()(item);
  const entry = useEntry(item.id);
  const { mutate, isPending } = useSettle();
  const answer = useHeldAnswer(isPending);
  const decides = item.event_type === "channel_binding_requested" && !!item.request_id;
  const declines = !!item.request_id;
  const title = TITLES.has(item.event_type) ? t(`matter.${item.event_type}`) : summary;
  return (
    <InboxEntry
      aria-label={summary}
      mark={<NotificationGlyph item={item} className="bg-muted size-9 rounded-full" />}
      title={title}
      source={item.agent ? t("sourceAt", { source: item.agent.name, when }) : when}
      fact={summary}
      entry={entry}
      answer={decides ? answer : undefined}
      actions={
        decides ? (
          <>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => answer.hold(true, () => mutate({ item, approved: true }))}
            >
              {t("step.approve")}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              data-second
              onClick={() => answer.hold(false, () => mutate({ item, approved: false }))}
            >
              {t("step.reject")}
            </Button>
          </>
        ) : (
          <>
            {item.context_url && (
              <Button asChild size="sm" variant="secondary">
                <To href={item.context_url} onClick={onRead}>
                  {t(`step.${STEPS[item.event_type] ?? "open"}`)}
                </To>
              </Button>
            )}
            <Button
              size="sm"
              variant="secondary"
              data-second
              disabled={isPending}
              onClick={() => mutate({ item, approved: false })}
            >
              {t(
                !declines
                  ? "step.done"
                  : item.event_type === "content_reported"
                    ? "step.dismiss"
                    : "step.decline",
              )}
            </Button>
          </>
        )
      }
    >
      <p>{summary}</p>
    </InboxEntry>
  );
}

/** What only informs, newest first, with several alike in a row as one entry that opens. */
export function NewsRows({
  items,
  onRead,
}: {
  items: readonly Notification[];
  onRead: (id: string) => Promise<void>;
}) {
  const read = (item: Notification) => void onRead(item.id).catch(() => {});
  return (
    <ul>
      {stackNews(items).map((stack) =>
        stack.all.length > 1 ? (
          <Stack key={stack.all.at(-1)?.id} stack={stack} onRead={read} />
        ) : (
          <li key={stack.item.id} className={styles.item}>
            <NewsRow item={stack.item} onRead={read} />
          </li>
        ),
      )}
    </ul>
  );
}

function Stack({
  stack,
  onRead,
}: {
  stack: NotificationStack;
  onRead: (item: Notification) => void;
}) {
  const t = useTranslations("inbox");
  const summary = useSummary()(stack.item);
  const when = useWhen()(stack.item);
  const { open, toggle } = useEntry(`stack-${stack.all.at(-1)?.id}`);
  // Folded away it is still there while it closes, and a reader cannot reach it.
  const [opened, setOpened] = useState(open);
  if (open && !opened) setOpened(true);
  return (
    <li className={styles.item} data-open={open || undefined}>
      <button type="button" aria-expanded={open} onClick={toggle} className={styles.row}>
        <Words
          item={stack.item}
          summary={summary}
          quiet={`${when} · ${t("andMore", { count: stack.all.length - 1 })}`}
        />
        <ChevronDown aria-hidden className={cn("size-4", styles.chevron)} />
      </button>
      <div className={styles.fold} inert={!open}>
        <ul className={styles.inside}>
          {opened &&
            stack.all.map((item) => (
              <li key={item.id}>
                <NewsRow item={item} onRead={onRead} inside />
              </li>
            ))}
        </ul>
      </div>
    </li>
  );
}

/** One notification as a row that leads where it happened, and is read by going there. */
export function NewsRow({
  item,
  onRead,
  inside = false,
}: {
  item: Notification;
  /** Absent in Done, where every row was read already. */
  onRead?: (item: Notification) => void;
  /** One of a stack, whose face and dot already stand above it. */
  inside?: boolean;
}) {
  const summary = useSummary()(item);
  const when = useWhen()(item);
  const unread = item.read_at === null;
  const press = () => {
    if (unread) onRead?.(item);
  };
  const words = <Words item={item} summary={summary} quiet={when} inside={inside} />;
  if (item.context_url)
    return (
      <To href={item.context_url} onClick={press} className={styles.row}>
        {words}
      </To>
    );
  return unread ? (
    <button type="button" onClick={press} className={styles.row}>
      {words}
    </button>
  ) : (
    <div className={styles.row}>{words}</div>
  );
}

function Words({
  item,
  summary,
  quiet,
  inside = false,
}: {
  item: Notification;
  summary: string;
  quiet: string;
  inside?: boolean;
}) {
  const t = useTranslations("notifications");
  const unread = item.read_at === null;
  return (
    <>
      {!inside && <NotificationGlyph item={item} className="bg-muted size-9 rounded-full" />}
      <span className={styles.words}>
        <span className={styles.summary}>
          <span className="sr-only">{t(unread ? "rowUnread" : "rowRead")} </span>
          {summary}
        </span>
        <span className={styles.quiet}>{quiet}</span>
      </span>
      {unread && !inside && <span aria-hidden data-unread className={styles.dot} />}
    </>
  );
}
