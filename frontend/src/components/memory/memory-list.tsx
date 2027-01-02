"use client";

import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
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
  /** What the icon stands for, said beside it. */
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
        className="bg-card hover:border-foreground/25 focus-visible:ring-ring flex h-full min-h-36 w-full flex-col items-start gap-4 rounded-2xl border p-5 text-start transition-colors outline-none focus-visible:ring-2"
      >
        <span
          className={cn(
            "line-clamp-4 text-base leading-6 break-words",
            muted && "text-muted-foreground",
          )}
        >
          {title}
        </span>
        <span className="text-muted-foreground mt-auto flex w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <span className="inline-flex items-center gap-1.5">
            <Icon className="size-3.5 shrink-0" aria-hidden />
            {iconLabel}
          </span>
          {children}
        </span>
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
