import Link from "next/link";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

const TILE =
  "group bg-card hover:border-foreground/20 focus-visible:ring-ring flex w-full min-w-0 flex-col overflow-hidden rounded-2xl border text-start outline-none transition-colors focus-visible:ring-2";
const LINE = "bg-foreground/10 h-1.5 rounded-full";

/** A first step into a project, under a drawing of what it leads to. */
export function StartTile({
  title,
  picture,
  href,
  onClick,
}: {
  title: string;
  picture: ReactNode;
} & ({ href: string; onClick?: undefined } | { href?: undefined; onClick: () => void })) {
  const body = (
    <>
      <span aria-hidden className="bg-muted/50 grid h-36 place-items-center px-6">
        {picture}
      </span>
      <span className="px-5 py-4 text-sm font-semibold">{title}</span>
    </>
  );
  return href !== undefined ? (
    <Link href={href} className={TILE}>
      {body}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={TILE}>
      {body}
    </button>
  );
}

const CARD = "bg-card border-border/80 rounded-lg border shadow-xs";

export function ChatPicture() {
  return (
    <span className="flex w-full max-w-52 flex-col gap-2">
      <span className={cn(CARD, "w-2/3 self-end p-2.5")}>
        <span className={cn(LINE, "block w-4/5")} />
      </span>
      <span className={cn(CARD, "w-5/6 space-y-1.5 p-2.5")}>
        <span className={cn(LINE, "block w-full")} />
        <span className={cn(LINE, "block w-3/5")} />
      </span>
    </span>
  );
}

export function TasksPicture() {
  return (
    <span className="grid w-full max-w-52 grid-cols-3 gap-2">
      {[2, 1, 1].map((cards, lane) => (
        <span key={lane} className="flex flex-col gap-2">
          <span className={cn(LINE, "w-1/2")} />
          {Array.from({ length: cards }, (_, card) => (
            <span key={card} className={cn(CARD, "block h-8 p-2")}>
              <span className={cn(LINE, "block w-4/5")} />
            </span>
          ))}
        </span>
      ))}
    </span>
  );
}

export function FilesPicture() {
  return (
    <span className="flex items-end justify-center">
      {["-rotate-6", "z-10 -mb-1 scale-110", "rotate-6"].map((turn) => (
        <span key={turn} className={cn(CARD, "-mx-1.5 h-20 w-15 space-y-1.5 p-2.5", turn)}>
          <span className={cn(LINE, "block w-3/5")} />
          <span className={cn(LINE, "block w-full")} />
          <span className={cn(LINE, "block w-4/5")} />
        </span>
      ))}
    </span>
  );
}
