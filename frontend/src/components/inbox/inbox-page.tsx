"use client";

import { CountPill } from "@/components/ui/count-pill";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { CheckCheck, Radar, SlidersHorizontal, UserCheck, type LucideIcon } from "lucide-react";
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
  Badge,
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
import { cn, timeAgo } from "@/lib/utils";
import { crossfade } from "@/lib/page-swap";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { InboxCards } from "./inbox-cards";
import { ApprovalsWaiting } from "./approvals-waiting";
import styles from "./inbox-row.module.css";
import { QuestionsWaiting } from "./questions-waiting";
import { SetupRows, useSetupSteps } from "./setup-steps";
import { SuggestionRows } from "./suggestion-rows";
import {
  useStackedWorkflowQuestions,
  WorkflowQuestionsWaiting,
} from "./workflow-questions-waiting";

type Filter = "all" | "approvals" | "watches" | "done";

const FILTERS: Filter[] = ["all", "approvals", "watches", "done"];

const FILTER_ICONS: Record<Filter, LucideIcon> = {
  all: InboxIcon,
  approvals: UserCheck,
  watches: Radar,
  done: CheckCheck,
};

const KEEPS: Record<Exclude<Filter, "done">, (item: Suggestion) => boolean> = {
  all: () => true,
  approvals: () => false,
  watches: (item) => item.kind === "finding",
};

/** `?filter=watches` from the Watches card opens the inbox already narrowed. */
function initialFilter(param: string | null): Filter {
  return FILTERS.find((each) => each === param) ?? "all";
}

/**
 * Everything the platform brought the person on its own (#2301): what their
 * watches found and what the nightly look proposed, open ones to act on and,
 * under Done, what they already took or declined - with the way back. One card,
 * read like a mailbox: the filters as tabs above it, a row per item.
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
  const open = filter === "done" ? [] : suggestions.filter(KEEPS[filter]);
  // A step or a tool call standing still until somebody decides is as urgent as
  // anything here, so it leads the list wherever urgent things are shown.
  const pending = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const workflowQuestions = useWaitingWorkflowQuestions();
  const approvals = pending.count;
  const isLoading = suggested.isLoading || pending.isLoading;
  const error = suggested.error ?? pending.error;
  const refetch = () => Promise.all([suggested.refetch(), pending.refetch()]);
  const showsUrgent = filter === "all" || filter === "approvals";
  const showsApprovals = showsUrgent && !isLoading && !error && approvals > 0;
  // What setup still needs is nobody waiting, so it closes the list and stays out
  // of every count, here and in the navigation.
  const setup = useSetupSteps();
  const showsSetup = setup.length > 0 && !isLoading && !error && filter === "all";
  const waiting = suggestions.length + approvals + questions.count + workflowQuestions.count;
  const showsQuestions = showsUrgent && (questions.items.length > 0 || !!questions.error);
  const showsWorkflowQuestions =
    showsUrgent && (workflowQuestions.items.length > 0 || !!workflowQuestions.error);
  const questionsLoading = questions.isLoading || workflowQuestions.isLoading;
  const loaded =
    !isLoading && !questionsLoading && !error && !questions.error && !workflowQuestions.error;
  const counted = loaded && waiting > 0;
  const blocked = approvals + questions.count + workflowQuestions.count;
  const counts: Partial<Record<Filter, number>> = { all: waiting, approvals: blocked };
  const changeFilter = (value: string) => {
    const next = FILTERS.find((each) => each === value);
    if (next) setFilter(next === "all" ? null : next);
  };

  const waitingWorkflowQuestions = useStackedWorkflowQuestions(workflowQuestions.items);
  // A phone reads what waits as cards, with buttons for a thumb. Anything not
  // loaded, empty or already decided falls back to the list.
  const cards = {
    questions: showsUrgent ? questions.items : [],
    workflowQuestions: showsUrgent ? waitingWorkflowQuestions : [],
    steps: showsUrgent ? pending.steps : [],
    tools: showsUrgent ? pending.tools : [],
    suggestions: open,
    setup: showsSetup ? setup : [],
  };
  const carded =
    phone && !preview && loaded && Object.values(cards).some((items) => items.length > 0);

  const list = (
    <ListCard
      fill={!preview}
      namedByPage
      title={t("title")}
      contentClassName={cn("p-0", styles.list)}
    >
      {showsQuestions && <QuestionsWaiting questions={questions} />}
      {showsWorkflowQuestions && <WorkflowQuestionsWaiting questions={workflowQuestions} />}
      {showsApprovals && (
        <ApprovalsWaiting
          tools={pending.tools}
          steps={pending.steps}
          decidesAll={pending.decidesAll}
        />
      )}
      {filter === "done" ? (
        <Decided />
      ) : isLoading || (showsUrgent && questionsLoading) ? (
        <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6 max-sm:px-3" />
      ) : error ? (
        <ErrorState
          className="my-6 flex-1"
          description={getErrorMessage(error, tErrors)}
          cta={{ label: ts("retry"), onClick: () => void refetch() }}
        />
      ) : open.length === 0 ? (
        !showsApprovals &&
        !showsQuestions &&
        !showsWorkflowQuestions &&
        !showsSetup && <Nothing filter={filter} />
      ) : (
        <SuggestionRows items={open} />
      )}
      {showsSetup && <SetupRows steps={setup} />}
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
          {carded ? <InboxCards inbox={cards} /> : list}
        </div>
      ) : (
        <Tabs value={filter} className="flex min-h-0 flex-1 flex-col" onValueChange={changeFilter}>
          <PageToolbar>
            <TabsList aria-label={t("filterLabel")} className="shrink-0" data-tour="inbox-filters">
              {FILTERS.map((value) => {
                const count = loaded ? (counts[value] ?? 0) : 0;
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

/** Nothing waits: where things come from, and for watches where they are set up. */
function Nothing({ filter }: { filter: Exclude<Filter, "done"> }) {
  const t = useTranslations("inbox");
  const router = useRouter();
  return (
    <ListCardEmpty
      icon={InboxIcon}
      title={t("empty.title")}
      description={t("empty.description")}
      cta={
        filter === "all" || filter === "watches"
          ? {
              label: t("empty.watches"),
              onClick: () => router.push(ROUTES.ROUTINES),
            }
          : undefined
      }
    />
  );
}

/** What the person already answered, newest first, and a way back for what they declined. */
function Decided() {
  const t = useTranslations("inbox");
  const tStatus = useTranslations("assistantSettings.suggestions");
  const tErrors = useTranslations("errors");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const ts = useTranslations("common");
  const { history, restore, isLoading, error, refetch } = useSuggestionHistory();
  if (isLoading)
    return <LoadingState variant="skeleton-list" rows={3} className="px-0 py-6 max-sm:px-3" />;
  if (error)
    return (
      <ErrorState
        className="my-6 flex-1"
        description={getErrorMessage(error, tErrors)}
        cta={{ label: ts("retry"), onClick: () => void refetch() }}
      />
    );
  const decided = history.filter((item) => item.status !== "open");
  if (decided.length === 0) {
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
  return (
    <ul className={styles.rows}>
      {decided.map((item) => (
        <li key={item.id} aria-label={item.title} className={styles.row}>
          <SuggestionMark
            suggestion={item}
            className={`bg-muted rounded-full shadow-none ${styles.mark}`}
          />
          <div className="min-w-0">
            <p className={styles.title}>{item.title}</p>
            <span className={styles.metadata}>
              {t("sourceAt", {
                source: t(`source.${item.kind}`),
                when: timeAgo(item.created_at, tTime, locale),
              })}
            </span>
            {item.detail && <p className={`${styles.detail} line-clamp-2`}>{item.detail}</p>}
          </div>
          <div className={styles.actions}>
            <Badge variant="secondary">{tStatus(`status.${item.status}`)}</Badge>
            {item.status === "dismissed" && (
              <Button
                size="sm"
                variant="outline"
                className="touch:min-h-11 h-8"
                onClick={() => bringBack(item.id)}
              >
                {tStatus("restore")}
              </Button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
