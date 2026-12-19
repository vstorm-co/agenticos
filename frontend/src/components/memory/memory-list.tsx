"use client";

import { Children, type ReactNode } from "react";
import { ChevronRight, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import { ListCardFootRow } from "@/components/ui";
import { PageNavigation, PaginationFooter } from "@/components/ui/pagination-bar";

export function MemoryRow({
  title,
  icon: Icon,
  iconLabel,
  children,
  onOpen,
  muted = false,
}: {
  title: string;
  icon: LucideIcon;
  /** What the icon stands for, when it is the only place the row says so. */
  iconLabel?: string;
  children?: ReactNode;
  onOpen: () => void;
  muted?: boolean;
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className="group hover:bg-foreground/4 focus-visible:ring-ring active:bg-foreground/6 flex w-full items-center gap-3 rounded-lg px-3 py-3 text-left transition-colors duration-150 outline-none focus-visible:ring-2 focus-visible:ring-inset"
      >
        <span
          title={iconLabel}
          className="text-muted-foreground/70 flex size-8 shrink-0 items-center justify-center self-start pt-1"
        >
          <Icon className="size-4" aria-hidden />
          {iconLabel && <span className="sr-only">{iconLabel}</span>}
        </span>
        <span className="min-w-0 flex-1 space-y-1.5">
          <span
            className={`line-clamp-2 max-w-4xl text-sm leading-6 font-normal ${muted ? "text-muted-foreground" : "text-foreground"}`}
          >
            {title}
          </span>
          {Children.toArray(children).length > 0 && (
            <span className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              {children}
            </span>
          )}
        </span>
        <ChevronRight
          className="text-muted-foreground/50 size-4 shrink-0 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-visible:opacity-100"
          aria-hidden
        />
      </button>
    </li>
  );
}

export function MemoryPager({
  skip,
  count,
  total,
  size,
  onPage,
}: {
  skip: number;
  count: number;
  total: number;
  size: number;
  onPage: (skip: number) => void;
}) {
  const t = useTranslations("pages.memory");
  if (total <= size && skip === 0) return null;
  return (
    <ListCardFootRow>
      <PaginationFooter
        count={t("showing", { from: count ? skip + 1 : 0, to: skip + count, total })}
      >
        <PageNavigation
          page={Math.floor(skip / size)}
          pageCount={Math.max(1, Math.ceil(total / size))}
          hasNext={skip + count < total}
          onPage={(page) => onPage(page * size)}
        />
      </PaginationFooter>
    </ListCardFootRow>
  );
}
