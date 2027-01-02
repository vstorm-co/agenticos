"use client";

import { useListSize } from "@/hooks/use-list-size";
import { Skeleton } from "@/components/ui/skeleton";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { BackgroundIcon } from "@/components/icons/product-icons";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { ArrowUpRight } from "lucide-react";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { ListCardEmpty } from "@/components/ui/list-card-empty";
import { FinishedCard, WorkingCard } from "@/components/work/work-cards";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

export default function WorkPage() {
  const t = useTranslations("workspaceHome");
  const router = useRouter();
  const tasks = useConversationTasks(null);
  const { can } = usePermissions();
  const active = tasks.data?.filter(taskIsActive) ?? [];
  const history = tasks.data?.filter((task) => !taskIsActive(task)) ?? [];
  useListSize("work", tasks.data && history.length);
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
      <div
        data-tour="workspace-background"
        className="flex min-h-0 flex-1 flex-col gap-8 overflow-y-auto"
      >
        {tasks.isPending ? (
          <div className="space-y-8">
            <div aria-hidden="true" className="space-y-3">
              <Skeleton className="my-0.5 h-4 w-24" />
              <Skeleton className="h-18 w-full rounded-2xl md:w-1/2 xl:w-1/3" />
            </div>
            <div className="space-y-3">
              <Skeleton className="my-0.5 h-4 w-20" />
              <CatalogLoading kind="work" />
            </div>
          </div>
        ) : tasks.error ? (
          <ErrorState cta={{ label: t("retry"), onClick: () => void tasks.refetch() }} />
        ) : active.length + history.length === 0 ? (
          <ListCardEmpty
            icon={BackgroundIcon}
            title={t("nothingRunning")}
            description={t("backgroundEmpty")}
            cta={{ label: t("backToChat"), onClick: () => router.push(ROUTES.CHAT) }}
          />
        ) : (
          <>
            <section aria-labelledby="work-active" className="space-y-3">
              <h2 id="work-active" className="text-sm font-semibold">
                {t("active")}
              </h2>
              {active.length > 0 ? (
                <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {active.map((task) => (
                    <li key={task.id}>
                      <WorkingCard
                        task={task}
                        stopping={tasks.stop.isPending}
                        onStop={() => tasks.stop.mutate(task.id)}
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted-foreground text-sm">{t("nothingRunning")}</p>
              )}
            </section>
            {history.length > 0 && (
              <section aria-labelledby="work-finished" className="space-y-3">
                <h2 id="work-finished" className="text-sm font-semibold">
                  {t("finished")}
                </h2>
                <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  {history.map((task) => (
                    <li key={task.id} className="grid">
                      <FinishedCard task={task} />
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
