"use client";

import Link from "next/link";
import { CalendarDays, Check, CloudOff } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { EMPTY_CARDS, type CardShape } from "@/lib/dashboard/next-steps";
import type { Period } from "@/lib/dashboard/period";
import type { WidgetId } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores/org-store";
import { useCardContext } from "./card-context";
import { WidgetOutline } from "./widget-outline";

/** A card's skeleton: the outline of what is about to stand there. */
export function WidgetSkeleton({
  shape = "list",
  rows,
  className,
}: {
  shape?: CardShape;
  rows?: number;
  className?: string;
}) {
  const t = useTranslations("dashboard.states");
  return (
    <div
      role="status"
      aria-label={t("loading")}
      className={cn("flex flex-1 animate-pulse flex-col motion-reduce:animate-none", className)}
    >
      <WidgetOutline shape={shape} rows={rows} fade={false} />
    </div>
  );
}

/** The step a card offers next, or null where it has none or the reader may not take it. */
export function useNextStep(widget: WidgetId): { label: string; href: string } | null {
  const t = useTranslations("dashboard.widgets");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const action = EMPTY_CARDS[widget].action;
  if (!action || (action.permission && !can(action.permission))) return null;
  const href = typeof action.href === "string" ? action.href : orgId && action.href(orgId);
  return href ? { label: t(`${widget}.empty.action`), href } : null;
}

/**
 * A card with nothing in it, saying which nothing.
 *
 * Never had any: the outline of what will stand there, one sentence and at most
 * one next step. Good news - no failures, nobody waiting: a tick, and nothing to
 * do. Nothing in the chosen window, or from the chosen agent: that, and the way
 * to a wider one, never "no runs yet".
 */
export function WidgetEmpty({
  widget,
  period,
  options,
  action,
}: {
  widget: WidgetId;
  /** The window the card was narrowed to, when a wider one could hold something. */
  period?: Period;
  options?: WidgetOptions;
  /** Replaces the card's link where its next step happens in place. */
  action?: ReactNode;
}) {
  const t = useTranslations("dashboard");
  const { still, onWiden } = useCardContext();
  const next = useNextStep(widget);
  const { shape } = EMPTY_CARDS[widget];

  if (options?.agentId || options?.userId) {
    return (
      <Notice icon={<CalendarDays aria-hidden />}>
        {t(options.agentId ? "states.noneFromAgent" : "states.noneFromPerson")}
      </Notice>
    );
  }
  if (period && shape) {
    return (
      <Notice
        icon={<CalendarDays aria-hidden />}
        action={
          onWiden && !options?.period && period.preset !== "90d" ? (
            <Button variant="secondary" size="sm" onClick={onWiden}>
              {t("states.widen")}
            </Button>
          ) : null
        }
      >
        {t(`states.none.${period.preset}`)}
      </Notice>
    );
  }
  if (!shape) {
    return (
      <Notice icon={<Check className="text-success" aria-hidden />} action={action}>
        {t(`widgets.${widget}.empty.title`)}
      </Notice>
    );
  }
  return (
    <div className="flex flex-1 flex-col">
      <WidgetOutline
        shape={shape}
        rows={3}
        className={cn(
          shape === "bars" && "min-h-28",
          !still && "animate-in fade-in duration-500 motion-reduce:animate-none",
        )}
      />
      <div className="flex flex-col items-center gap-3 pt-3 text-center">
        <p className="text-sm">{t(`widgets.${widget}.empty.title`)}</p>
        {action === undefined && next ? (
          <Button asChild variant="secondary" size="sm">
            <Link href={next.href}>{next.label}</Link>
          </Button>
        ) : (
          action
        )}
      </div>
    </div>
  );
}

/** One read failed: this card says so and retries alone. */
export function WidgetErrorBody({ onRetry }: { onRetry: () => void }) {
  const t = useTranslations("dashboard.errors");
  return (
    <Notice
      icon={<CloudOff aria-hidden />}
      action={
        <Button variant="secondary" size="sm" onClick={onRetry}>
          {t("retry")}
        </Button>
      }
    >
      {t("title")}
    </Notice>
  );
}

function Notice({
  icon,
  action,
  children,
}: {
  icon: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 py-6 text-center">
      <span className="bg-muted text-muted-foreground grid size-10 place-items-center rounded-xl [&_svg]:size-5">
        {icon}
      </span>
      <p className="text-muted-foreground text-sm">{children}</p>
      {action}
    </div>
  );
}
