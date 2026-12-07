"use client";

import Link from "next/link";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { SuggestionPriority } from "./suggestion-priority";
import { Skeleton } from "@/components/ui/skeleton";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { ROUTES } from "@/lib/constants";
import { suggestionChatPrompt } from "@/lib/suggestion-chat-prompt";
import { timeAgo } from "@/lib/utils";
import { SuggestionMark, urgentFirst, useSuggestionSource } from "./suggestion-actions";

const PREVIEW_LIMIT = 3;

/** The top item from the approval queue, followed by a short journal of Inbox topics. */
export function ChatHomeInbox({ onDiscuss }: { onDiscuss: (prompt: string) => void }) {
  const suggested = useSuggestions();
  const pending = usePendingApprovals();
  const t = useTranslations("chat.homeInbox");
  const common = useTranslations("common");
  const inbox = useTranslations("inbox");
  const nav = useTranslations("nav");
  const draft = useTranslations("inbox.chatDraft");
  const runs = useTranslations("pages.runs");
  const review = useTranslations("dashboard.widgets.approvals");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const action = useActionPhrase();
  const { sourceOf } = useSuggestionSource();
  const loading = suggested.isLoading || pending.isLoading;
  const failed = suggested.error || pending.error;
  const items = urgentFirst(
    suggested.suggestions.toSorted((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)),
  ).slice(0, PREVIEW_LIMIT);
  const hasContent = pending.count > 0 || items.length > 0;
  const request = pending.tools[0];
  const step = pending.steps[0];
  const detail = request ? action(request.tool_id) : step?.title;
  const actor = request
    ? (request.subagent_name ?? request.agent_name ?? runs("anAgent"))
    : step?.workflow_name;

  return (
    <section className="min-w-0 space-y-3" aria-label={nav("inbox")} aria-busy={loading}>
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <h3 className="text-muted-foreground text-sm font-medium">{nav("inbox")}</h3>
        <Link
          href={ROUTES.INBOX}
          className="text-muted-foreground hover:text-foreground touch:min-h-11 inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-md px-2 text-xs"
        >
          {t("openInbox")}
          <ArrowRight className="size-3.5 shrink-0 rtl:rotate-180" aria-hidden />
        </Link>
      </div>
      {failed && (
        <div
          className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs"
          role="status"
        >
          <p>{t(hasContent ? "refreshFailed" : "failed")}</p>
          <button
            type="button"
            className="text-foreground touch:min-h-11 underline"
            onClick={() => {
              void suggested.refetch();
              void pending.refetch();
            }}
          >
            {common("retry")}
          </button>
        </div>
      )}
      {pending.count > 0 && (
        <Link
          href={pending.decidesAll ? "/runs?tab=approvals" : ROUTES.INBOX}
          className="hover:bg-warning/10 focus-visible:ring-ring flex min-h-14 min-w-0 items-center gap-3 rounded-lg px-3 py-2 text-start outline-none focus-visible:ring-2"
        >
          <ShieldCheck className="text-warning m-1 size-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 space-y-0.5">
            {detail ? (
              <span className="text-foreground block text-sm [overflow-wrap:anywhere]">
                {request && actor ? (
                  runs.rich("wantsTo", {
                    actor,
                    tool: detail.charAt(0).toLowerCase() + detail.slice(1),
                    strong: (value) => <strong className="font-semibold">{value}</strong>,
                  })
                ) : (
                  <span className="font-medium">{actor ? `${actor} · ${detail}` : detail}</span>
                )}
              </span>
            ) : null}
            <span className="text-warning-ink block text-xs">
              {t("approvals", { count: pending.count })}
            </span>
          </span>
          <span className="text-foreground/90 flex shrink-0 items-center gap-1.5 text-xs font-medium">
            {review("review")}
            <ArrowRight className="size-3.5 rtl:rotate-180" aria-hidden />
          </span>
        </Link>
      )}
      {items.length > 0 && (
        <ol className="ms-6 grid gap-1.5 border-s ps-2.5 @max-sm:ms-3">
          {items.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                className="hover:bg-muted/55 focus-visible:ring-ring flex min-h-11 w-full min-w-0 items-center gap-3 rounded-lg px-2 py-1 text-start outline-none focus-visible:ring-2"
                onClick={() => onDiscuss(suggestionChatPrompt(item, draft))}
              >
                <SuggestionMark
                  suggestion={item}
                  className="size-8 [&>img]:size-5 [&>svg]:size-5"
                />
                <span className="min-w-0 flex-1 leading-snug">
                  <span className="block text-sm font-medium [overflow-wrap:anywhere]">
                    {item.title}
                  </span>
                  <span className="text-muted-foreground block text-xs">
                    {sourceOf(item)?.name ?? inbox(`source.${item.kind}`)} ·{" "}
                    <time dateTime={item.created_at}>
                      {timeAgo(item.created_at, tTime, locale)}
                    </time>
                  </span>
                </span>
                {item.urgent && <SuggestionPriority />}
              </button>
            </li>
          ))}
        </ol>
      )}
      {!hasContent &&
        (loading ? (
          <Skeleton className="h-14 rounded-lg" />
        ) : (
          !failed && (
            <p className="text-muted-foreground text-[13px] leading-relaxed">{t("empty")}</p>
          )
        ))}
    </section>
  );
}
