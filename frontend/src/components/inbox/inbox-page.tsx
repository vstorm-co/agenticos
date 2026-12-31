"use client";

import { useEffect, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CountPill } from "@/components/ui/count-pill";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { CheckCheck, Hand, SlidersHorizontal, Sparkles, type LucideIcon } from "lucide-react";
import { InboxIcon as InboxIcon } from "@/components/icons/product-icons";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { YourSuggestions } from "@/components/assistant/your-suggestions";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import { ErrorState, LoadingState } from "@/components/states";
import { useUrlState } from "@/hooks/use-url-state";
import { PageToolbar } from "@/components/ui/page-toolbar";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { SuggestionMark } from "@/components/chat/suggestion-actions";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  Dialog,
  DialogTrigger,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  Button,
  ListCard,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { useSuggestionHistory, useSuggestions } from "@/hooks/use-suggestions";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { Suggestion } from "@/lib/suggestions-api";
import { timeAgo } from "@/lib/utils";
import { crossfade } from "@/lib/page-swap";
import { useNotificationInbox, useUnreadNotificationCount } from "@/hooks/use-notifications";
import { markAllNotificationsRead } from "@/lib/notifications-api";
import { qk } from "@/lib/query-keys";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { ApprovalsWaiting } from "./approvals-waiting";
import { InboxEntries, InboxEntry, useEntry } from "./inbox-entry";
import { cn } from "@/lib/utils";
import { NewsRow, NewsRows, WaitingNotifications } from "./notification-rows";
import { QuestionsWaiting } from "./questions-waiting";
import { SetupRows, useSetupSteps } from "./setup-steps";
import { SuggestionRows } from "./suggestion-rows";
import { WorkflowQuestionsWaiting } from "./workflow-questions-waiting";

type Filter = "all" | "waiting" | "new" | "done";

const FILTERS: Filter[] = ["all", "waiting", "new", "done"];

const FILTER_ICONS: Record<Filter, LucideIcon> = {
  all: InboxIcon,
  waiting: Hand,
  new: Sparkles,
  done: CheckCheck,
};

/** Links from before the Inbox took in the notifications name what waited by its source. */
function initialFilter(param: string | null): Filter {
  if (param === "approvals" || param === "watches") return "waiting";
  return FILTERS.find((each) => each === param) ?? "all";
}

/**
 * Everything the platform has for the person, in one place: what waits for their
 * answer, which leaves only once it is settled, then what is new, which leaves once
 * read. Under Done is what they answered or read, with the way back for a declined
 * suggestion. A matter is one entry here however many ways it was sent.
 */
export function InboxPage({ preview = false }: { preview?: boolean }) {
  const phone = usePhoneLayout();
  const t = useTranslations("inbox");
  const ts = useTranslations("common");
  const tErrors = useTranslations("errors");
  const suggested = useSuggestions();
  const { suggestions } = suggested;
  const [asked, setFilter] = useUrlState("filter");
  // The chat sheet shows all pending items. Its host owns the URL.
  const filter = preview ? "all" : initialFilter(asked);
  const waits = useNotificationInbox(true, "waiting");
  const showsNews = filter === "all" || filter === "new";
  const news = useNotificationInbox(showsNews, "news");
  useSeenElsewhere();
  // A step or a tool call standing still until somebody decides is as urgent as
  // anything here, so it leads the list wherever urgent things are shown.
  const pending = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const workflowQuestions = useWaitingWorkflowQuestions();
  const approvals = pending.count;
  const isLoading = suggested.isLoading || pending.isLoading || waits.isLoading;
  const refused = suggested.error ?? pending.error;
  const error = refused ? getErrorMessage(refused, tErrors) : waits.error;
  const refetch = () => {
    void suggested.refetch();
    void pending.refetch();
    waits.refetch();
  };
  const showsUrgent = filter === "all" || filter === "waiting";
  const showsApprovals = showsUrgent && !isLoading && !error && approvals > 0;
  // What setup still needs is nobody waiting, so it closes the list and stays out
  // of every count, here and in the navigation.
  const setup = useSetupSteps();
  const showsSetup = setup.length > 0 && !isLoading && !error && filter === "all";
  const waiting =
    suggestions.length +
    approvals +
    questions.count +
    workflowQuestions.count +
    waits.notifications.length;
  const showsQuestions = showsUrgent && (questions.items.length > 0 || !!questions.error);
  const showsWorkflowQuestions =
    showsUrgent && (workflowQuestions.items.length > 0 || !!workflowQuestions.error);
  const questionsLoading = questions.isLoading || workflowQuestions.isLoading;
  const loaded =
    !isLoading && !questionsLoading && !error && !questions.error && !workflowQuestions.error;
  const counted = loaded && waiting > 0;
  const quiet =
    !showsApprovals &&
    !showsQuestions &&
    !showsWorkflowQuestions &&
    !showsSetup &&
    suggestions.length === 0 &&
    waits.notifications.length === 0;
  const loadingWaits = isLoading || questionsLoading;
  const fresh = news.notifications;
  // Nothing at all is one message, not an empty part above another.
  const nothing =
    quiet &&
    !loadingWaits &&
    !error &&
    (filter === "waiting" || (fresh.length === 0 && !news.isLoading && !news.error));
  const changeFilter = (value: string) => {
    const next = FILTERS.find((each) => each === value);
    if (next) setFilter(next === "all" ? null : next);
  };

  const list = (
    <ListCard fill={!preview} namedByPage title={t("title")} contentClassName="p-0">
      <InboxEntries>
        {filter === "done" && <Decided />}
        {showsUrgent && nothing && <Nothing />}
        {showsUrgent && !nothing && (loadingWaits || error || !quiet) && (
          <section aria-labelledby="inbox-waiting">
            <PartTitle id="inbox-waiting" hidden={filter !== "all"}>
              {t("filter.waiting")}
            </PartTitle>
            {showsQuestions && <QuestionsWaiting questions={questions} />}
            {showsWorkflowQuestions && <WorkflowQuestionsWaiting questions={workflowQuestions} />}
            {showsApprovals && (
              <ApprovalsWaiting
                tools={pending.tools}
                steps={pending.steps}
                decidesAll={pending.decidesAll}
              />
            )}
            {loadingWaits ? (
              <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6 max-sm:px-3" />
            ) : error ? (
              <ErrorState
                className="my-6 flex-1"
                description={error}
                cta={{ label: ts("retry"), onClick: refetch }}
              />
            ) : (
              <>
                {suggestions.length > 0 && <SuggestionRows items={suggestions} />}
                {waits.notifications.length > 0 && (
                  <WaitingNotifications items={waits.notifications} onRead={waits.markRead} />
                )}
                {waits.hasMore && <More onClick={waits.loadMore} busy={waits.isLoadingMore} />}
              </>
            )}
            {showsSetup && <SetupRows steps={setup} />}
          </section>
        )}
        {showsNews && !(filter === "all" && (nothing || loadingWaits)) && (
          <News news={news} alone={filter === "new"} />
        )}
      </InboxEntries>
    </ListCard>
  );

  if (preview) return list;

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <Dialog>
            <DialogTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="max-sm:size-11 max-sm:rounded-full"
                title={t("preferences")}
                aria-label={t("preferences")}
              >
                <SlidersHorizontal className="size-4" aria-hidden />
              </Button>
            </DialogTrigger>
            <DialogContent className={DIALOG_FORM}>
              <DialogHeader>
                <DialogTitle>{t("preferences")}</DialogTitle>
                <DialogDescription className="sr-only">
                  {t("preferencesDescription")}
                </DialogDescription>
              </DialogHeader>
              <YourSuggestions />
            </DialogContent>
          </Dialog>
        }
      />
      {phone ? (
        <div className="flex min-h-0 flex-1 flex-col gap-2">
          <div className="flex shrink-0 items-center gap-2" data-tour="inbox-filters">
            <Select
              value={filter}
              onValueChange={(next) =>
                crossfade(document.getElementById("main"), () => changeFilter(next))
              }
            >
              <SelectTrigger
                aria-label={t("filterLabel")}
                className="bg-control h-11 w-full min-w-0 rounded-full border-transparent px-4"
              >
                <SelectValue />
                {filter === "all" && counted && (
                  <CountPill aria-label={t("waiting", { count: waiting })} className="ms-auto">
                    {waiting}
                  </CountPill>
                )}
              </SelectTrigger>
              <SelectContent>
                {FILTERS.map((value) => {
                  const Icon = FILTER_ICONS[value];
                  return (
                    <SelectItem key={value} value={value}>
                      <span className="flex items-center gap-2">
                        <Icon className="text-muted-foreground size-4" aria-hidden />
                        {t(`filter.${value}`)}
                      </span>
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>
          </div>
          {list}
        </div>
      ) : (
        <Tabs value={filter} className="flex min-h-0 flex-1 flex-col" onValueChange={changeFilter}>
          <PageToolbar>
            <TabsList aria-label={t("filterLabel")} className="shrink-0" data-tour="inbox-filters">
              {FILTERS.map((value) => {
                const count = counted && value === "waiting" ? waiting : 0;
                return (
                  <TabsTrigger key={value} value={value} className="gap-2 px-3">
                    {t(`filter.${value}`)}
                    {count > 0 && (
                      <span
                        aria-label={t("waiting", { count })}
                        className="text-muted-foreground text-xs tabular-nums"
                      >
                        {count}
                      </span>
                    )}
                  </TabsTrigger>
                );
              })}
            </TabsList>
          </PageToolbar>
          {/* One panel whose value is always the active one, so every tab's
            `aria-controls` names the list it narrows. */}
          <TabsContent value={filter} className="flex min-h-0 flex-1 flex-col">
            {list}
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}

/** The heading of one part, with its own action at the end of the line. */
function PartTitle({
  id,
  hidden = false,
  quiet = false,
  action,
  children,
}: {
  id: string;
  hidden?: boolean;
  /** The open tab says it already, so only its action is shown. */
  quiet?: boolean;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div
      data-part-title
      className={
        hidden
          ? "sr-only"
          : cn("flex min-h-12 items-end justify-between gap-3 pb-2", quiet && "justify-end")
      }
    >
      <h2 id={id} className={quiet ? "sr-only" : "text-muted-foreground text-sm font-medium"}>
        {children}
      </h2>
      {action}
    </div>
  );
}

function More({ onClick, busy }: { onClick: () => void; busy: boolean }) {
  const t = useTranslations("notifications");
  return (
    <div className="border-t py-3 text-center">
      <Button variant="ghost" size="sm" onClick={onClick} disabled={busy}>
        {t("loadMore")}
      </Button>
    </div>
  );
}

function News({
  news,
  alone,
}: {
  news: ReturnType<typeof useNotificationInbox>;
  /** The only part shown, so having nothing is said rather than left out. */
  alone: boolean;
}) {
  const t = useTranslations("inbox");
  const tn = useTranslations("notifications");
  const ts = useTranslations("common");
  const { notifications, isLoading, error } = news;
  if (!isLoading && !error && notifications.length === 0)
    return alone ? <ListCardEmpty icon={InboxIcon} title={t("newEmpty")} /> : null;
  return (
    <section aria-labelledby="inbox-new">
      <PartTitle
        id="inbox-new"
        quiet={alone}
        action={
          notifications.length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground -me-2 -mb-1"
              onClick={() => void news.markAllRead().catch(() => {})}
            >
              {tn("markAllRead")}
            </Button>
          )
        }
      >
        {t("filter.new")}
      </PartTitle>
      {isLoading ? (
        <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6 max-sm:px-3" />
      ) : error ? (
        <ErrorState
          className="my-6"
          description={error}
          cta={{ label: ts("retry"), onClick: news.refetch }}
        />
      ) : (
        <NewsRows items={notifications} onRead={news.markRead} />
      )}
      {news.hasMore && <More onClick={news.loadMore} busy={news.isLoadingMore} />}
    </section>
  );
}

/**
 * Notifications of what the Inbox lists as itself have no row to be read in, so
 * opening the Inbox reads them. One with an outcome stays: a call may be due for it.
 */
function useSeenElsewhere() {
  const client = useQueryClient();
  const { count } = useUnreadNotificationCount();
  const unread = count > 0;
  useEffect(() => {
    if (!unread) return;
    void markAllNotificationsRead(undefined, "elsewhere")
      .then(({ marked }) =>
        marked > 0
          ? client.invalidateQueries({ queryKey: qk.notifications.unreadCount() })
          : undefined,
      )
      .catch(() => {});
  }, [unread, client]);
}

/** Nothing waits and nothing is new: where things come from. */
function Nothing() {
  const t = useTranslations("inbox");
  const router = useRouter();
  return (
    <ListCardEmpty
      icon={InboxIcon}
      title={t("empty.title")}
      description={t("empty.description")}
      cta={{ label: t("empty.watches"), onClick: () => router.push(ROUTES.ROUTINES) }}
    />
  );
}

/** What the person answered or read, newest first, and a way back for what they declined. */
function Decided() {
  const t = useTranslations("inbox");
  const tStatus = useTranslations("assistantSettings.suggestions");
  const tErrors = useTranslations("errors");
  const ts = useTranslations("common");
  const { history, restore, isLoading, error, refetch } = useSuggestionHistory();
  const past = useNotificationInbox(true, "done");
  if (isLoading || past.isLoading)
    return <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6 max-sm:px-3" />;
  if (error || past.error)
    return (
      <ErrorState
        className="my-6 flex-1"
        description={error ? getErrorMessage(error, tErrors) : (past.error ?? undefined)}
        cta={{
          label: ts("retry"),
          onClick: () => {
            void refetch();
            past.refetch();
          },
        }}
      />
    );
  const decided = history.filter((item) => item.status !== "open");
  if (decided.length === 0 && past.notifications.length === 0) {
    return <ListCardEmpty icon={InboxIcon} title={t("doneEmpty")} />;
  }
  const bringBack = async (id: string) => {
    try {
      await restore(id);
      toast.success(tStatus("restored"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  // Older pages of notifications come one by one; an answer older than what is
  // loaded waits for its place among them.
  const oldest = past.hasMore ? Date.parse(past.notifications.at(-1)?.created_at ?? "") : 0;
  const rows = [
    ...past.notifications.map((item) => ({
      at: Date.parse(item.created_at),
      row: (
        <li key={item.id} className="border-t first:border-t-0">
          <NewsRow item={{ ...item, read_at: item.read_at ?? item.created_at }} onRead={() => {}} />
        </li>
      ),
    })),
    ...decided.map((item) => ({
      at: Date.parse(item.created_at),
      row: <DecidedEntry key={item.id} item={item} onRestore={() => void bringBack(item.id)} />,
    })),
  ].filter(({ at }) => at >= oldest);
  return (
    <>
      <ul>{rows.sort((a, b) => b.at - a.at).map(({ row }) => row)}</ul>
      {past.hasMore && <More onClick={past.loadMore} busy={past.isLoadingMore} />}
    </>
  );
}

/** Its answer stands where the first button was, and the way back where the second one was. */
function DecidedEntry({ item, onRestore }: { item: Suggestion; onRestore: () => void }) {
  const t = useTranslations("inbox");
  const tStatus = useTranslations("assistantSettings.suggestions");
  const tTime = useTranslations("time");
  const locale = useLocale();
  return (
    <InboxEntry
      aria-label={item.title}
      mark={
        <SuggestionMark suggestion={item} className="bg-muted size-9 rounded-full shadow-none" />
      }
      title={item.title}
      source={t("sourceAt", {
        source: t(`source.${item.kind}`),
        when: timeAgo(item.created_at, tTime, locale),
      })}
      fact={item.detail}
      entry={useEntry(item.id)}
      actions={
        <>
          <span className="text-muted-foreground grid place-items-center text-sm">
            {tStatus(`status.${item.status}`)}
          </span>
          {item.status === "dismissed" && (
            <Button size="sm" variant="secondary" onClick={onRestore}>
              {tStatus("restore")}
            </Button>
          )}
        </>
      }
    >
      {item.detail && <p className="whitespace-pre-wrap">{item.detail}</p>}
    </InboxEntry>
  );
}
