"use client";

import { BackgroundIcon } from "@/components/icons/product-icons";

import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { ArrowUpRight, Check, Circle, Loader2, Square } from "lucide-react";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";
import { usePermissions } from "@/hooks/use-permissions";
import { timeAgo } from "@/lib/utils";
import { Perm } from "@/types/permissions";

export default function WorkPage() {
  const t = useTranslations("workspaceHome");
  const ts = useTranslations("chat.backgroundTasks");
  const tt = useTranslations("time");
  const locale = useLocale();
  const tasks = useConversationTasks(null);
  const { can } = usePermissions();
  const [view, setView] = useState<"active" | "history">("active");
  const active = tasks.data?.filter(taskIsActive) ?? [];
  const history = tasks.data?.filter((task) => !taskIsActive(task)) ?? [];
  const visible = view === "active" ? active : history;
  const counts = { active: active.length, history: history.length };
  return (
    <div className="flex w-full flex-1 flex-col gap-6">
      <PageHeader
        title={t("background")}
        description={t("backgroundDescription")}
        // A cross-link, not the page's action: inline on a desktop, behind the
        // header's menu on a phone rather than a lone row under the title.
        secondaryActions={
          can(Perm.agentsView) ? (
            <Button variant="outline" asChild>
              <Link href="/routines">
                {t("routines")}
                <ArrowUpRight className="size-4" aria-hidden />
              </Link>
            </Button>
          ) : undefined
        }
      />
      {/* In progress and History are views of the page: the page's tab strip
          above the card, as on Runs, not a second strip drawn inside it. */}
      <Tabs
        value={view}
        onValueChange={(next) => setView(next === "history" ? "history" : "active")}
        className="flex min-h-0 flex-1 flex-col"
      >
        <TabsList aria-label={t("background")} className="shrink-0">
          {(["active", "history"] as const).map((tab) => (
            <TabsTrigger key={tab} value={tab}>
              {t(tab)}
              {counts[tab] > 0 && (
                <span className="bg-foreground/10 text-foreground/80 ml-2 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums">
                  {counts[tab]}
                </span>
              )}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent
          value={view}
          data-tour="workspace-background"
          className="bg-card mt-2 flex min-h-0 flex-1 flex-col overflow-y-auto rounded-xl border max-md:rounded-none max-md:border-0 max-md:bg-transparent md:overflow-hidden"
        >
          {tasks.isPending ? (
            <LoadingState variant="skeleton-list" rows={3} />
          ) : tasks.error ? (
            <ErrorState cta={{ label: t("retry"), onClick: () => void tasks.refetch() }} />
          ) : visible.length ? (
            <ul className="divide-y md:px-5">
              {visible.map((task) => (
                <li
                  key={task.id}
                  className="group relative flex items-start gap-3 py-3 md:gap-4 md:py-5"
                >
                  <div className="bg-muted text-muted-foreground mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg max-md:bg-(--domain-workspace-subtle) max-md:text-(--domain-workspace)">
                    {taskIsActive(task) ? (
                      <Loader2
                        className="size-4 animate-spin motion-reduce:animate-none"
                        aria-hidden
                      />
                    ) : task.status === "completed" ? (
                      <Check className="size-4" aria-hidden />
                    ) : (
                      <Circle className="size-4" aria-hidden />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <Link
                      href={`/chat?id=${encodeURIComponent(task.conversation_id)}`}
                      className="text-sm font-medium wrap-anywhere hover:underline max-md:after:absolute max-md:after:inset-0"
                    >
                      {task.title}
                    </Link>
                    <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                      <span>{ts(`status.${task.status}`)}</span>
                      <span>{timeAgo(task.created_at, tt, locale)}</span>
                      {task.delivery === "interrupted" && <span>{ts("returnInterrupted")}</span>}
                    </div>
                    {task.outcome && (
                      <p className="text-muted-foreground mt-1 line-clamp-3 text-sm leading-relaxed max-md:line-clamp-2 max-md:text-xs md:mt-3">
                        {task.outcome}
                      </p>
                    )}
                  </div>
                  {taskIsActive(task) && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="relative max-md:min-h-11"
                      disabled={tasks.stop.isPending}
                      onClick={() => tasks.stop.mutate(task.id)}
                      aria-label={ts("stop", { title: task.title })}
                    >
                      <Square className="size-3" aria-hidden />
                      {t("stop")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <div className="mx-auto flex w-full max-w-lg flex-1 flex-col items-center justify-center px-4 py-16 text-center">
              <div className="bg-muted text-muted-foreground mb-5 flex size-12 items-center justify-center rounded-2xl">
                <BackgroundIcon className="size-5" aria-hidden />
              </div>
              <h2 className="text-lg font-medium">
                {t(view === "active" ? "nothingRunning" : "noHistory")}
              </h2>
              <p className="text-muted-foreground mt-2 text-sm leading-relaxed">
                {t(view === "active" ? "backgroundEmpty" : "historyDescription")}
              </p>
              {view === "active" && (
                <Button variant="outline" className="mt-6" asChild>
                  <Link href="/chat">
                    {t("backToChat")}
                    <ArrowUpRight className="size-4" aria-hidden />
                  </Link>
                </Button>
              )}
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
