"use client";

import { CircleAlert, Search, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { PeekingAgent, waitsForFirst } from "@/components/illustrations/peeking-agent";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";

export interface ListCardEmptyAction {
  /** The empty list offers the same action as the page's floating + button. */
  repeatsPageCreate?: boolean;
  label: ReactNode;
  onClick: () => void;
}

/** There is nothing in the list yet, or (with `onClearFilters`) nothing matches. */
interface NothingYet {
  icon: LucideIcon;
  title: string;
  /** One sentence. */
  description?: ReactNode;
  /**
   * The one way to a first item, and only when the page header offers none.
   * The create action belongs in the page header; repeating it here put two
   * "New …" buttons on one screen. Pass it for a list whose page has no
   * header action - a list inside a tab or a section - and leave it out
   * otherwise.
   */
  cta?: ListCardEmptyAction;
  /**
   * A second way to a first item beside `cta` - a template beside a blank one.
   * With it the two are the state's own start, drawn as a choice (the
   * alternative, then `cta` as the primary), even when the page header offers
   * `cta` too: a list with nothing in it leads somewhere instead of pointing up.
   */
  alternative?: ListCardEmptyAction;
  /**
   * Filters are active and hid every row: the state says nothing matches,
   * draws a search glyph and offers "Clear filters" instead of `cta`. Pass it
   * only while a filter is set (`active ? clear : undefined`).
   */
  onClearFilters?: () => void;
  error?: undefined;
  onRetry?: undefined;
  className?: string;
}

/** The request failed: the list is unknown, not empty. */
interface LoadFailed {
  /** The query's error; its message is the description. */
  error: unknown;
  onRetry: () => void;
  /** Defaults to "Couldn't load this list". */
  title?: string;
  icon?: undefined;
  description?: undefined;
  cta?: undefined;
  alternative?: undefined;
  onClearFilters?: undefined;
  className?: string;
}

export type ListCardEmptyProps = NothingYet | LoadFailed;

/**
 * The one empty state of a list, drawn *inside* its `ListCard`: one sentence,
 * one button (two with `alternative`), centred in whatever height the card has (a `fill` card
 * keeps the page's height).
 *
 * Three states, never confused with each other - a failed request drawn as
 * "No agents yet" told a reader their work was gone:
 * - nothing yet: `icon`, `title`, `description`, and `cta` only when the page
 *   header has no create action;
 * - nothing matches: add `onClearFilters`;
 * - could not load: `error` and `onRetry`.
 */
export function ListCardEmpty(props: ListCardEmptyProps) {
  const t = useTranslations("ui");
  const tErrors = useTranslations("errors");
  if (props.onRetry) {
    return (
      <Frame
        role="alert"
        state="failed"
        className={cn("flex-1", props.className)}
        icon={CircleAlert}
        title={props.title ?? t("couldNotLoad")}
        description={getErrorMessage(props.error, tErrors)}
        action={{ label: t("retry"), onClick: props.onRetry }}
      />
    );
  }
  const filtered = props.onClearFilters;
  return (
    <Frame
      state={filtered ? "filtered" : "none"}
      // A filtered list stays near the toolbar that filtered it.
      className={cn(!filtered && "flex-1", props.className)}
      icon={filtered ? Search : props.icon}
      title={props.title}
      description={props.description}
      action={filtered ? { label: t("clearFilters"), onClick: filtered } : props.cta}
      alternative={filtered ? undefined : props.alternative}
    />
  );
}

function Frame({
  icon,
  title,
  description,
  action,
  alternative,
  className,
  role,
  state,
}: {
  /** Read by `ListCard`, which drops its "0 …" count over a list with nothing yet. */
  state: "none" | "filtered" | "failed";
  icon: LucideIcon;
  title: string;
  description?: ReactNode;
  action?: ListCardEmptyAction;
  alternative?: ListCardEmptyAction;
  className?: string;
  role?: "alert";
}) {
  const peeks = state === "none" && waitsForFirst(icon);
  const words = (
    <>
      <p className={cn(!peeks && "mt-3", "text-foreground text-base font-semibold tracking-tight")}>
        {title}
      </p>
      {description && (
        <p className="text-muted-foreground mx-auto mt-1.5 max-w-sm text-sm leading-relaxed text-pretty">
          {description}
        </p>
      )}
      {action && alternative ? (
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <Button variant="outline" onClick={alternative.onClick}>
            {alternative.label}
          </Button>
          <Button onClick={action.onClick}>{action.label}</Button>
        </div>
      ) : (
        action && (
          <Button className="mt-4" variant="outline" size="sm" onClick={action.onClick}>
            {action.label}
          </Button>
        )
      )}
    </>
  );
  return (
    <div
      data-slot="list-empty"
      data-empty={state}
      data-empty-create={action?.repeatsPageCreate || undefined}
      role={role}
      className={cn(
        "flex min-h-56 shrink-0 flex-col items-center justify-center px-6 py-8 text-center",
        className,
      )}
    >
      {peeks ? (
        <PeekingAgent>{words}</PeekingAgent>
      ) : (
        <>
          <EmptyIllustration icon={icon} />
          {words}
        </>
      )}
    </div>
  );
}
