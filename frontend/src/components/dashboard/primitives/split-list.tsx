"use client";

import { useLocale } from "next-intl";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface SplitPart {
  id: string;
  label: ReactNode;
  value: number;
  /** A CSS colour: these are parts of one whole, so colour is what tells them apart. */
  color: string;
  display?: ReactNode;
}

/** Parts of one whole: a bar cut into them, and each named with its figure. */
export function SplitList({ parts, className }: { parts: SplitPart[]; className?: string }) {
  const locale = useLocale();
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  return (
    <div className={className}>
      <div aria-hidden className="bg-muted mt-1 mb-2 flex h-2 gap-0.5 overflow-hidden rounded-full">
        {parts
          .filter((part) => part.value > 0)
          .map((part) => (
            <span
              key={part.id}
              style={{
                background: part.color,
                width: `${Math.max(2, (part.value / total) * 100)}%`,
              }}
            />
          ))}
      </div>
      <ul>
        {parts.map((part) => (
          <li key={part.id} className={cn("flex min-h-10 items-center gap-3 text-sm")}>
            <span
              aria-hidden
              className="size-2 shrink-0 rounded-full"
              style={{ background: part.color }}
            />
            <span className="min-w-0 flex-1 truncate">{part.label}</span>
            <span className="tabular-nums">
              {part.display ?? part.value.toLocaleString(locale)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
