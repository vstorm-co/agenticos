"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useId, type ReactNode } from "react";

import type { PageAccess } from "@/components/dashboard/page-header";

type RowProps = {
  name: string;
  /** A distinguishing detail, such as a user's email when names can repeat. */
  subtitle?: string;
  /** A second detail, on a line of its own so that a long one never hides the first. */
  detail?: string;
  avatar: ReactNode;
  access?: PageAccess;
  label?: string;
  actions?: ReactNode;
  /** One control always in reach at the row's end, outside its target. */
  trailing?: ReactNode;
  archived?: string;
  busy?: boolean;
  "aria-haspopup"?: "dialog";
  "data-agent-id"?: string;
  "data-tour"?: string;
} & ({ href: string; onOpen?: never } | { href?: never; onOpen: () => void });

export function PhoneResourceIcon({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden
      className="bg-muted grid size-10 place-items-center rounded-xl [&>svg]:size-5"
    >
      {children}
    </span>
  );
}

/** One full-width target. Any list-only shortcuts sit a left swipe away, outside the link and in keyboard tab order. */
export function PhoneResourceRow({
  name,
  subtitle,
  detail,
  avatar,
  access,
  label,
  href,
  onOpen,
  actions,
  trailing,
  busy,
  archived,
  ...data
}: RowProps) {
  const avatarId = useId();
  const accessId = useId();
  const subtitleId = useId();
  const detailId = useId();
  const target = {
    ...data,
    "aria-label": label ?? name,
    "aria-describedby": [avatarId, access && accessId, subtitle && subtitleId, detail && detailId]
      .filter(Boolean)
      .join(" "),
    "aria-busy": busy,
    "data-slot": "phone-resource-row",
    className:
      "phone-resource-row focus-visible:ring-ring flex w-full min-w-0 shrink-0 snap-start items-center gap-4 rounded-2xl p-3 text-start outline-none focus-visible:ring-2 focus-visible:ring-inset aria-busy:pointer-events-none aria-busy:opacity-50",
  };
  const content = (
    <>
      <span className="relative grid size-10 shrink-0 place-items-center">
        <span id={avatarId} className="contents">
          {avatar}
        </span>
        {access && (
          <span
            id={accessId}
            className="bg-background text-muted-foreground absolute -end-1.5 -bottom-1.5 grid size-5 place-items-center rounded-full"
            role="img"
            aria-label={access.label}
            title={access.label}
          >
            <access.icon aria-hidden className="size-3" />
          </span>
        )}
      </span>
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <span className="text-foreground line-clamp-2 text-base leading-5 font-[550]">{name}</span>
        {subtitle && (
          <span
            id={subtitleId}
            className="text-muted-foreground mt-0.5 line-clamp-2 text-xs leading-4"
          >
            {subtitle}
          </span>
        )}
        {detail && (
          <span id={detailId} className="text-muted-foreground block text-xs leading-4">
            {detail}
          </span>
        )}
      </span>
      {archived && <span className="text-muted-foreground text-xs">{archived}</span>}
      {!trailing && (
        <ChevronRight
          className="text-muted-foreground size-4 shrink-0 rtl:rotate-180"
          aria-hidden
        />
      )}
    </>
  );
  const row =
    href !== undefined ? (
      <Link href={href} {...target}>
        {content}
      </Link>
    ) : (
      <button type="button" onClick={onOpen} {...target}>
        {content}
      </button>
    );
  if (trailing)
    return (
      <div className="flex min-w-0 items-center gap-2">
        <div className="min-w-0 flex-1">{row}</div>
        <div className="flex shrink-0 items-center">{trailing}</div>
      </div>
    );
  return actions ? (
    <div
      data-row-shortcuts
      className="flex min-w-0 snap-x snap-mandatory [scrollbar-width:none] items-center overflow-x-auto overscroll-x-contain"
    >
      {row}
      <div className="flex shrink-0 snap-end items-center gap-1 px-2">{actions}</div>
    </div>
  ) : (
    row
  );
}
