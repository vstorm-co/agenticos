"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";

/** Leave equal room on both sides so the result count cannot move the controls off center. */
export function PaginationFooter({
  count,
  children,
  className,
}: {
  count: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "grid min-h-9 shrink-0 items-center justify-items-center gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]",
        className,
      )}
    >
      <p className="text-muted-foreground min-w-0 text-center text-sm break-words tabular-nums sm:justify-self-start sm:text-start">
        {count}
      </p>
      {children}
    </div>
  );
}

/**
 * The pager for a list the server pages — the counterpart of `Pager` in
 * `list-controls.tsx`, which pages a list the client already holds.
 *
 * One control instead of the three dialects the admin pages grew (#284):
 * a "showing X–Y of N" range, chevron buttons, nothing when there is one page.
 * The page-size select stays in the caller's toolbar — which sizes a page
 * offers is the page's decision, which page is shown is this control's.
 */
export function PaginationBar({
  page,
  pageSize,
  total,
  isLoading,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  isLoading?: boolean;
  onPage: (page: number) => void;
}) {
  const tc = useTranslations("common");
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  // One page has nowhere to go: "1–3 of 3" and a disabled "1 / 1" only took a
  // phone's last lines. A page past the last still shows the way back.
  if (pageCount <= 1 && page === 0) return null;

  const start = total === 0 ? 0 : page * pageSize + 1;
  const end = Math.min(total, (page + 1) * pageSize);

  return (
    <PaginationFooter count={isLoading ? tc("loading") : tc("rangeOfTotal", { start, end, total })}>
      <PageNavigation
        page={page}
        pageCount={pageCount}
        hasNext={page < pageCount - 1}
        isLoading={isLoading}
        onPage={onPage}
      />
    </PaginationFooter>
  );
}

/** The pager stands after a phone's last row, so the next page starts from its first one. */
function listTop(nav: HTMLElement | null) {
  if (!nav?.closest('[data-list-frame="page"]')) return;
  for (let box = nav.parentElement; box; box = box.parentElement)
    if (box.scrollTop > 0) box.scrollTop = 0;
}

/** Shared navigation for counted pages and cursor-backed lists. */
export function PageNavigation({
  page,
  pageCount,
  hasNext,
  isLoading = false,
  onPage,
}: {
  page: number;
  pageCount?: number;
  hasNext: boolean;
  isLoading?: boolean;
  onPage: (page: number) => void;
}) {
  const t = useTranslations("ui");
  const pageLabel = useTranslations("kb");
  const phone = usePhoneLayout();
  const nav = useRef<HTMLDivElement>(null);
  const go = (next: number) => {
    onPage(next);
    if (phone) listTop(nav.current);
  };
  // Cursor-based lists can only move one page at a time.
  const numbered = phone && pageCount !== undefined && page < pageCount;
  const first = numbered ? Math.max(0, Math.min(page - 1, pageCount - 3)) : 0;
  return (
    <div ref={nav} data-page-navigation className="mx-auto flex w-fit items-center gap-1">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="size-8 p-0 max-md:size-11 max-md:rounded-full"
        disabled={page <= 0 || isLoading}
        onClick={() => go(page - 1)}
        aria-label={t("previousPage")}
      >
        <ChevronLeft className="size-4" aria-hidden />
      </Button>
      {numbered &&
        Array.from({ length: Math.min(3, pageCount) }, (_, offset) => {
          const target = first + offset;
          return (
            <Button
              type="button"
              key={target}
              size="sm"
              variant={target === page ? "default" : "ghost"}
              aria-label={pageLabel("pageNumber", { number: target + 1 })}
              aria-current={target === page ? "page" : undefined}
              disabled={isLoading}
              className="size-11 rounded-full p-0 tabular-nums"
              onClick={() => {
                if (target !== page) go(target);
              }}
            >
              {target + 1}
            </Button>
          );
        })}
      {pageCount !== undefined && (
        <span
          className={
            numbered
              ? "sr-only"
              : "text-foreground/80 min-w-12 px-2 text-center text-sm font-medium tabular-nums"
          }
          aria-live="polite"
          aria-atomic="true"
        >
          {page + 1} / {pageCount}
        </span>
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="size-8 p-0 max-md:size-11 max-md:rounded-full"
        disabled={!hasNext || isLoading}
        onClick={() => go(page + 1)}
        aria-label={t("nextPage")}
      >
        <ChevronRight className="size-4" aria-hidden />
      </Button>
    </div>
  );
}
