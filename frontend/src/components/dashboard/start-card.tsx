"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Check } from "lucide-react";
import { Button } from "@/components/ui";
import { Meter } from "@/components/ui/meter";
import { useAgents, usePermissions } from "@/hooks";
import { useConnectedAccounts } from "@/hooks/use-connected-accounts";
import { useMcpConnections } from "@/hooks/use-mcp-connections";
import { useOrgTriggers } from "@/hooks/use-org-triggers";
import { useStart } from "@/hooks/use-start";
import { ROUTES } from "@/lib/constants";
import { useAuthStore } from "@/stores";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "./widget-frame";
import { WidgetSkeleton } from "./widget-states";

interface Step {
  id: "chat" | "about" | "connect" | "routine" | "agent";
  href: string;
  done: boolean;
}

/**
 * The first things worth doing, ticked off by what the account really holds.
 * Only the steps this person may take are offered. Null once it is hidden.
 */
export function StartCard({ className }: { className?: string }) {
  const t = useTranslations("dashboard.start");
  const start = useStart();
  const { can } = usePermissions();
  const user = useAuthStore((state) => state.user);
  const builds = can(Perm.agentsCreate);
  const runs = can(Perm.agentsRun);
  const { agents, isLoading: agentsLoading } = useAgents();
  const servers = useMcpConnections();
  const accounts = useConnectedAccounts("personal", { provider: "all" });
  const routines = useOrgTriggers(can(Perm.agentsView));

  if (start.data?.dismissed) return null;

  const steps: Step[] = [
    ...(runs
      ? [{ id: "chat" as const, href: ROUTES.CHAT, done: start.data?.has_activity === true }]
      : []),
    { id: "about", href: ROUTES.SETTINGS_PROFILE, done: Boolean(user?.about || user?.job_title) },
    {
      id: "connect",
      href: ROUTES.MCP_SERVERS,
      done: servers.connections.length > 0 || accounts.accounts.length > 0,
    },
    ...(runs
      ? [{ id: "routine" as const, href: ROUTES.ROUTINES, done: routines.triggers.length > 0 }]
      : []),
    ...(builds
      ? [
          {
            id: "agent" as const,
            href: ROUTES.AGENTS,
            done: agents.some((agent) => agent.owner_user_id === user?.id),
          },
        ]
      : []),
  ];
  const done = steps.filter((step) => step.done).length;
  const next = steps.find((step) => !step.done)?.id;
  const loading =
    start.isLoading ||
    agentsLoading ||
    servers.isLoading ||
    accounts.isLoading ||
    routines.isLoading;

  return (
    <div className={className}>
      <WidgetFrame title={t("title")}>
        <Button
          variant="ghost"
          size="sm"
          className="text-muted-foreground absolute end-3 top-3.5"
          disabled={start.save.isPending}
          onClick={() => start.save.mutate({ dismissed: true })}
        >
          {t("hide")}
        </Button>
        {loading ? (
          <WidgetSkeleton rows={steps.length} />
        ) : (
          <>
            <div className="mb-2 flex items-center gap-3">
              <Meter share={done / steps.length} label={t("title")} className="min-w-0 flex-1" />
              <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                {t("progress", { done, total: steps.length })}
              </span>
            </div>
            <ol>
              {steps.map((step) => (
                <li
                  key={step.id}
                  className={cn(
                    "relative -mx-3 flex min-h-11 items-center gap-3 rounded-xl px-3",
                    step.id === next && "bg-foreground/[0.04] py-3",
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      "grid size-5 shrink-0 place-items-center rounded-full border",
                      step.done
                        ? "bg-foreground text-background border-transparent"
                        : "border-foreground/30",
                    )}
                  >
                    {step.done ? <Check className="size-3" /> : null}
                  </span>
                  <span className="min-w-0 flex-1">
                    <Link
                      href={step.href}
                      className={cn(
                        "focus-visible:ring-ring rounded-md text-sm font-medium outline-none before:absolute before:inset-0 focus-visible:ring-2",
                        step.done && "text-muted-foreground line-through",
                      )}
                    >
                      {t(`steps.${step.id}.title`)}
                      {step.done ? <span className="sr-only"> {t("done")}</span> : null}
                    </Link>
                    {step.id === next ? (
                      <span className="text-muted-foreground block text-xs">
                        {t(`steps.${step.id}.hint`)}
                      </span>
                    ) : null}
                  </span>
                  {step.id === next ? (
                    <Button asChild size="sm" className="relative" tabIndex={-1} aria-hidden>
                      <Link href={step.href}>{t(`steps.${step.id}.action`)}</Link>
                    </Button>
                  ) : null}
                </li>
              ))}
            </ol>
          </>
        )}
      </WidgetFrame>
    </div>
  );
}
