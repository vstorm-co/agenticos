"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { CircleAlert, ExternalLink, Sparkles, TriangleAlert } from "lucide-react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { CellMeta } from "@/types/tables";

const STATE = {
  filled: { Icon: Sparkles, tone: "text-muted-foreground" },
  needs_review: { Icon: TriangleAlert, tone: "text-amber-600 dark:text-amber-400" },
  failed: { Icon: CircleAlert, tone: "text-destructive" },
} as const;

/**
 * The mark on a cell an agent filled: how sure it was, and on opening, why and
 * where from. A cell marked for review is amber, one it could not fill red; a
 * person who edits the cell takes it over, and the mark goes with the edit.
 *
 * Sources are links the agent named, checked on the server to be web addresses.
 */
export function CellFillBadge({ meta, className }: { meta: CellMeta; className?: string }) {
  const t = useTranslations("tables.agentFill.cell");
  const { Icon, tone } = STATE[meta.state];
  const label = t(meta.state);
  return (
    <Popover>
      <PopoverTrigger
        className={cn(
          "hover:bg-accent focus-visible:ring-ring inline-flex items-center gap-0.5 rounded px-1 text-xs focus-visible:ring-1 focus-visible:outline-none",
          tone,
          className,
        )}
        aria-label={label}
        title={label}
        onClick={(event) => event.stopPropagation()}
      >
        <Icon className="size-3.5" aria-hidden />
        {meta.sources.length > 0 && <span className="tabular-nums">{meta.sources.length}</span>}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72 space-y-2 text-sm">
        <p className={cn("flex items-center gap-1.5 font-medium", tone)}>
          <Icon className="size-4" aria-hidden /> {label}
        </p>
        {meta.note && <p className="text-muted-foreground">{meta.note}</p>}
        {meta.sources.length > 0 ? (
          <ul className="space-y-1">
            {meta.sources.map((source) => (
              <li key={source.url} className="min-w-0">
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer nofollow"
                  className="text-foreground inline-flex max-w-full items-center gap-1 underline-offset-2 hover:underline"
                >
                  <span className="truncate">{source.title || source.url}</span>
                  <ExternalLink className="size-3 shrink-0" aria-hidden />
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">{t("noSources")}</p>
        )}
        {meta.run_id && (
          <Link
            href={`/runs?run=${encodeURIComponent(meta.run_id)}`}
            className="text-xs underline-offset-2 hover:underline"
          >
            {t("openRun")}
          </Link>
        )}
      </PopoverContent>
    </Popover>
  );
}
