"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import type { ReactNode } from "react";

import { PreviewBand } from "@/components/ui/preview-band";
import type { WidgetId } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { useNextStep } from "../widget-states";

export interface Thumb {
  id: string;
  href: string;
  title: string;
  sub?: ReactNode;
  tint: string;
  picture: ReactNode;
}

/**
 * Things worth recognising by sight: a picture, its name, when it changed.
 *
 * As many as one row of the card holds - two in a third of the page, three from
 * a half up. With fewer, the last place offers the next one.
 */
export function ThumbGrid({ thumbs, next }: { thumbs: Thumb[]; next?: WidgetId }) {
  const step = useNextStep(next ?? "recent-visuals");
  const tiles = thumbs.slice(0, 3);
  // The third place exists only on a wide card.
  const place = (index: number) => (index === 2 ? "hidden @min-[34rem]/widget:block" : undefined);
  return (
    <ul className="grid grid-cols-2 gap-4 @min-[34rem]/widget:grid-cols-3">
      {tiles.map((thumb, index) => (
        <li key={thumb.id} className={cn("min-w-0", place(index))}>
          <Link
            href={thumb.href}
            className="group/thumb focus-visible:ring-ring block rounded-xl outline-none focus-visible:ring-2"
          >
            <PreviewBand
              tint={thumb.tint}
              className="ring-border group-hover/thumb:ring-foreground/25 mx-0 mt-0 mb-2.5 rounded-xl ring-1 transition-shadow"
            >
              {thumb.picture}
            </PreviewBand>
            <span className="block truncate text-sm font-medium">{thumb.title}</span>
            {thumb.sub ? (
              <span className="text-muted-foreground block truncate text-xs">{thumb.sub}</span>
            ) : null}
          </Link>
        </li>
      ))}
      {next && step && tiles.length < 3 ? (
        <li className={place(tiles.length)}>
          <Link
            href={step.href}
            className="text-muted-foreground hover:text-foreground hover:border-foreground/30 flex h-31 flex-col items-center justify-center gap-2 rounded-xl border border-dashed text-sm transition-colors"
          >
            <Plus className="size-5" aria-hidden />
            {step.label}
          </Link>
        </li>
      ) : null}
    </ul>
  );
}
