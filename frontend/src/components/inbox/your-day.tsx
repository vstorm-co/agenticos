"use client";

import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { ArrowUpRight, Check, ChevronDown, MessageSquare, Sunrise } from "lucide-react";
import { Button } from "@/components/ui";
import { useYourDay } from "@/hooks/use-your-day";
import { getErrorMessage } from "@/lib/api-error";
import type { DayItem } from "@/lib/your-day-api";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";
import { toast } from "sonner";

const groupedKinds = new Set<DayItem["kind"]>([
  "question",
  "finding",
  "manual",
  "failed",
  "budget",
  "finished",
]);

type DecisionGroup = [DayItem, ...DayItem[]];

/** Preserve the first occurrence of each group in the server's priority order. */
function byDecision(items: DayItem[]): DecisionGroup[] {
  const groups = new Map<string, DecisionGroup>();
  for (const item of items) {
    const key = groupedKinds.has(item.kind) ? item.kind : item.key;
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  return Array.from(groups.values());
}

export function YourDayCard() {
  const { entry, error, refetch, read } = useYourDay();
  const t = useTranslations("inbox.day");
  const inbox = useTranslations("inbox");
  const errors = useTranslations("errors");
  const common = useTranslations("common");
  const locale = useLocale();
  const router = useConsoleRouter();
  const [expanded, setExpanded] = useState(false);
  if (error)
    return (
      <div
        role="alert"
        className="flex items-center justify-between gap-2 border-b px-5 py-3 text-sm"
      >
        {t("title")} · {getErrorMessage(error, errors)}
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          {common("retry")}
        </Button>
      </div>
    );
  if (!entry) return null;
  const allGroups = byDecision(entry.items);
  const groups = expanded ? allGroups : allGroups.slice(0, 4);
  const discuss = async (item: DayItem) => {
    const { data: fresh, error: failure } = await refetch();
    if (failure) return toast.error(getErrorMessage(failure, errors));
    const current = fresh?.items.find((row) => row.key === item.key);
    if (
      !fresh?.reply_agent_id ||
      !current ||
      fresh.generated_at !== entry.generated_at ||
      fresh.reply_agent_id !== entry.reply_agent_id ||
      current.label !== item.label ||
      current.href !== item.href ||
      current.kind !== item.kind ||
      current.count !== item.count ||
      current.revision !== item.revision
    ) {
      return toast.error(t("changed"));
    }
    const quoted = JSON.stringify({
      source: current.href,
      topic: t("kind." + current.kind),
      label: current.label,
      count: current.count,
    });
    useAgenticOSAskStore.getState().ask(t("draft", { item: quoted }), fresh.reply_agent_id);
    const request = useAgenticOSAskStore.getState().request;
    router.push(
      "/chat?new=day-" +
        request?.id +
        "&dayDraft=" +
        request?.id +
        "&with=" +
        encodeURIComponent(fresh.reply_agent_id),
    );
  };
  const renderItem = (item: DayItem) => {
    const label = t("kind." + item.kind);
    return (
      <li className="flex items-center gap-2 py-1" key={item.key}>
        <Link
          href={item.href}
          prefetch={false}
          className="min-w-0 flex-1 py-1.5 text-sm hover:underline"
        >
          <span className="text-muted-foreground me-2 text-xs">
            {label}
            {item.mentioned && item.kind !== "mention" && " · " + t("kind.mention")}
            {item.source && " · " + t("source." + item.source)}
            {item.due_at && " · " + new Date(item.due_at).toLocaleDateString(locale)}
            {item.ended_at && (
              <time dateTime={item.ended_at}>
                {" · " +
                  new Date(item.ended_at).toLocaleString(locale, {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
              </time>
            )}
          </span>
          <span className="break-words">{item.label || item.count}</span>
          {item.label && item.count > 1 && <span> · {item.count}</span>}
          <ArrowUpRight aria-hidden className="text-muted-foreground ms-1 inline size-3.5" />
        </Link>
        {entry.reply_agent_id && item.kind !== "dispute" && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={inbox("discuss") + " · " + (item.label || label)}
            title={inbox("discuss")}
            onClick={() => void discuss(item)}
          >
            <MessageSquare className="size-4" />
          </Button>
        )}
      </li>
    );
  };
  return (
    <section
      id="your-day"
      aria-labelledby="your-day-heading"
      className="border-b px-4 py-4 sm:px-5"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Sunrise className="text-muted-foreground size-4" aria-hidden />
        <h2 className="text-sm font-semibold" id="your-day-heading">
          {t("title")}
        </h2>
        <time dateTime={entry.generated_at} className="text-muted-foreground text-xs">
          {new Date(entry.generated_at).toLocaleDateString(locale, {
            weekday: "short",
            day: "numeric",
            month: "short",
          })}
        </time>
        {!entry.read && (
          <Button
            className="ms-auto"
            size="sm"
            variant="ghost"
            disabled={read.isPending}
            onClick={() => read.mutate(entry.generated_at)}
          >
            <Check className="size-4" />
            {t("read")}
          </Button>
        )}
      </div>
      <p className="mt-2 max-w-prose text-sm leading-6 break-words">
        {entry.summary ?? (entry.state === "changed" ? t("changed") : t("sources"))}
      </p>
      {entry.incomplete.length > 0 && (
        <p className="text-muted-foreground mt-1 text-xs">
          {t("partial")} {entry.incomplete.map((source) => t("affected." + source)).join(", ")}
        </p>
      )}
      <ul className="mt-2 divide-y">
        {groups.map((group) => {
          const first = group[0];
          if (group.length === 1) return renderItem(first);
          return (
            <li key={first.kind}>
              <details className="group py-1">
                <summary className="flex cursor-pointer list-none items-center gap-2 py-1.5 text-sm">
                  <ChevronDown
                    aria-hidden
                    className="text-muted-foreground size-4 -rotate-90 group-open:rotate-0"
                  />
                  {t("kind." + first.kind)}
                  <span className="text-muted-foreground text-xs tabular-nums">
                    {group.reduce((sum, item) => sum + item.count, 0)}
                  </span>
                </summary>
                <ul className="ms-5 divide-y">{group.map(renderItem)}</ul>
              </details>
            </li>
          );
        })}
      </ul>
      {allGroups.length > 4 && (
        <Button
          variant="ghost"
          size="sm"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          <ChevronDown aria-hidden className={expanded ? "size-4 rotate-180" : "size-4"} />
          {expanded ? t("less") : t("all", { count: entry.items.length })}
        </Button>
      )}
    </section>
  );
}
