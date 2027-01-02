"use client";

import type { MouseEventHandler, ReactNode } from "react";
import { cn } from "@/lib/utils";

interface PreviewCardProps {
  title: string;
  detail: string;
  icon: ReactNode;
  /** A picture of the thing itself, in the icon's place. */
  cover?: ReactNode;
  preview?: {
    label: string;
    expanded: boolean;
    controls: string;
    onClick: MouseEventHandler<HTMLButtonElement>;
  };
  indicator?: ReactNode;
  children?: ReactNode;
  className?: string;
}

/** One hit area for the preview. The independent action sits above it. */
export function PreviewCard({
  title,
  detail,
  icon,
  cover,
  preview,
  indicator,
  children,
  className,
}: PreviewCardProps) {
  const caption = (
    <>
      {cover ? (
        <span className="block aspect-[4/3] w-24 shrink-0 overflow-hidden rounded-lg border">
          {cover}
        </span>
      ) : (
        <span className="text-document-link flex size-9 shrink-0 items-center justify-center rounded-lg bg-blue-500/10">
          {icon}
        </span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-base leading-5 font-normal" title={title}>
          {title}
        </span>
        <span className="text-muted-foreground mt-0.5 block truncate text-sm leading-4">
          {detail}
        </span>
      </span>
    </>
  );
  return (
    <section
      aria-label={title}
      className={cn(
        "@container relative isolate my-1 flex w-full max-w-lg items-center gap-2 overflow-hidden rounded-xl border p-3 transition-colors motion-reduce:transition-none max-md:py-2",
        preview?.expanded ? "border-transparent bg-blue-500/10" : "bg-card border-foreground/10",
        className,
      )}
    >
      {preview ? (
        <button
          type="button"
          data-press-feedback="quiet"
          className="hover:after:bg-foreground/5 active:after:bg-foreground/10 focus-visible:after:ring-ring flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-start outline-none select-none after:absolute after:inset-0 after:rounded-xl after:transition-colors focus-visible:after:ring-2 focus-visible:after:ring-inset motion-reduce:after:transition-none"
          aria-label={preview.label}
          aria-expanded={preview.expanded}
          aria-controls={preview.expanded ? preview.controls : undefined}
          onClick={preview.onClick}
        >
          {caption}
          {indicator}
        </button>
      ) : (
        <span className="flex min-w-0 flex-1 items-center gap-3">{caption}</span>
      )}
      {children}
    </section>
  );
}

export const PREVIEW_CARD_ACTION =
  "bg-foreground/10 text-foreground hover:bg-foreground/15 focus-visible:ring-ring inline-flex h-8 min-w-8 shrink-0 items-center justify-center gap-2 rounded-lg px-2 text-sm font-normal outline-none focus-visible:ring-2 max-md:size-11 max-md:rounded-full";
