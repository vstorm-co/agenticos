"use client";

import { useLocale } from "next-intl";
import { useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";
import { formatShare } from "../format";

export interface SplitPart {
  id: string;
  label: ReactNode;
  value: number;
  /** A CSS colour: these are parts of one whole, so colour is what tells them apart. */
  color: string;
  /** Whose part it is, drawn on the block and beside the name instead of the colour. */
  icon?: ReactNode;
  display?: ReactNode;
}

/**
 * Parts of one whole: a bar cut into blocks, and each named with its figure.
 *
 * Pointing at a block, or at its line, widens it and stands the others back;
 * a tap holds it, which is the same on a phone.
 */
export function SplitList({ parts, className }: { parts: SplitPart[]; className?: string }) {
  const locale = useLocale();
  const [pointed, setPointed] = useState<string | null>(null);
  const [held, setHeld] = useState<string | null>(null);
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  const active = pointed ?? held;
  const over = (id: string) => ({
    onPointerEnter: () => setPointed(id),
    onPointerLeave: () => setPointed(null),
    "data-active": active === id || undefined,
    "data-quiet": (active !== null && active !== id) || undefined,
  });
  return (
    <div className={className}>
      <div aria-hidden className="mt-1 mb-2 flex h-9 gap-1">
        {parts
          .filter((part) => part.value > 0)
          .map((part) => (
            <span
              key={part.id}
              data-split-block
              {...over(part.id)}
              onClick={() => setHeld((id) => (id === part.id ? null : part.id))}
              className="flex min-w-3 cursor-pointer items-center justify-center overflow-hidden rounded-lg transition-[flex-grow,opacity] duration-300 ease-out data-quiet:opacity-45 motion-reduce:transition-none"
              style={{
                background: part.color,
                flexGrow: (part.value / total) * (active === part.id ? 1.6 : 1),
                flexBasis: 0,
              }}
            >
              {part.icon && part.value / total >= 0.14 ? part.icon : null}
            </span>
          ))}
      </div>
      <ul>
        {parts.map((part) => (
          <li
            key={part.id}
            {...over(part.id)}
            className="flex min-h-10 items-center gap-3 text-sm transition-opacity duration-200 data-quiet:opacity-55"
          >
            {part.icon ?? (
              <span
                aria-hidden
                className="size-2 shrink-0 rounded-full"
                style={{ background: part.color }}
              />
            )}
            <span className="min-w-0 flex-1 truncate">{part.label}</span>
            <span
              className={cn(
                "text-muted-foreground text-xs tabular-nums transition-opacity duration-200",
                active === part.id ? "opacity-100" : "opacity-0",
              )}
            >
              {formatShare(total > 0 ? part.value / total : 0, locale)}
            </span>
            <span className="tabular-nums">
              {part.display ?? part.value.toLocaleString(locale)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
