import { Fragment, type ComponentType, type CSSProperties, type ReactNode } from "react";

import type { RingTone } from "@/components/ui/status-ring";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const DOT: Record<RingTone, string> = {
  live: "bg-success",
  draft: "bg-warning",
  off: "bg-muted-foreground/50",
};

/** The band's box: out to the card's own edges, above its text. */
const BAND =
  "pointer-events-none relative -mx-5 -mt-5 mb-5 h-31 max-w-none shrink-0 overflow-hidden rounded-t-[0.8125rem]"; // i18n-exempt: class names, not copy

/**
 * The top of a gallery card: what the thing looks like, before what it is called.
 *
 * A soft tint of one pastel holds a drawing of the content - an agent's face, a
 * table's first rows, a base's files, a workflow's first steps - and a chip says
 * its state. The drawing repeats what the resource's own page shows, so it is
 * hidden from assistive technology; the chip is not.
 */
export function PreviewBand({
  tint,
  chip,
  className,
  children,
}: {
  /** A CSS colour; the band mixes it into the card's own surface in both themes. */
  tint: string;
  chip?: ReactNode;
  /** For a card with its own padding, or content that needs a taller band. */
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      data-slot="preview-band"
      style={{ "--tint": tint } as CSSProperties}
      className={cn(
        BAND,
        "bg-[color-mix(in_oklab,var(--tint)_50%,var(--color-card))] dark:bg-[color-mix(in_oklab,var(--tint)_26%,var(--color-card))]",
        className,
      )}
    >
      <div aria-hidden className="absolute inset-0">
        {children}
      </div>
      {chip}
    </div>
  );
}

/** The band's place while the list loads. */
export function PreviewBandLoading({ className }: { className?: string }) {
  return <Skeleton data-slot="preview-band" className={cn(BAND, "rounded-b-none", className)} />;
}

/** A state or a count on the band's corner; `tone` puts a dot before a state. */
export function PreviewChip({ tone, children }: { tone?: RingTone; children: ReactNode }) {
  return (
    <span
      data-preview-status={tone}
      className="bg-card/90 text-foreground absolute end-3 top-3 flex h-6.5 items-center gap-2 rounded-full px-3 text-xs font-semibold first-letter:uppercase"
    >
      {tone && <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT[tone])} />}
      <span className="first-letter:uppercase">{children}</span>
    </span>
  );
}

/* Under the pointer the papers spread: what is inside, without opening it. */
const SPREAD = "transition-[translate,rotate] duration-300 ease-out motion-reduce:transition-none"; // i18n-exempt: class names, not copy

const SHEETS = [
  "-translate-x-28 top-10 -rotate-7 group-hover/resource:-translate-x-36 group-hover/resource:-translate-y-2 group-hover/resource:-rotate-12",
  "translate-x-6 top-10 rotate-7 group-hover/resource:translate-x-14 group-hover/resource:-translate-y-2 group-hover/resource:rotate-12",
  "-translate-x-11 top-6 group-hover/resource:-translate-y-2",
];

/** Three sheets of paper, each naming a kind of file the collection holds. */
export function FilePreview({ types }: { types: readonly string[] }) {
  // The front sheet is drawn last and carries the first kind.
  const labels = [types[1], types[2], types[0]];
  return SHEETS.map((place, index) => (
    <span
      key={place}
      className={cn(
        "bg-card ring-foreground/6 absolute left-1/2 flex h-28 w-22 flex-col gap-2 rounded-t-xl px-3 py-3 ring-1",
        SPREAD,
        place,
      )}
    >
      {labels[index] ? (
        <span className="max-w-full self-start truncate rounded-md bg-(--tint) px-1.5 py-1 text-xs leading-none font-bold text-[#17181c] uppercase">
          {labels[index]}
        </span>
      ) : (
        <span className="h-4.5 w-8 rounded-md bg-(--tint) opacity-50" />
      )}
      {["w-full", "w-4/5", "w-full", "w-1/2"].map((width, line) => (
        <span key={line} className={cn("bg-accent h-[5px] shrink-0 rounded-full", width)} />
      ))}
    </span>
  ));
}

/** A workflow's first steps as their icons on one line. */
export function StepsPreview({
  icons,
}: {
  icons: readonly ComponentType<{ className?: string }>[];
}) {
  return (
    // Below the chip, which a row of four would otherwise run under.
    <span className="absolute inset-x-0 top-9 bottom-0 flex items-center justify-center">
      {icons.map((Icon, index) => (
        <Fragment key={index}>
          {index > 0 && <span className="bg-foreground/35 h-0.5 w-7.5" />}
          <span
            style={{ "--step": index } as CSSProperties}
            className="step-hop bg-card text-foreground grid size-11.5 place-items-center rounded-[0.9375rem]"
          >
            <Icon className="size-5" />
          </span>
        </Fragment>
      ))}
    </span>
  );
}

/** A folder with its papers showing, and the project's own mark on the front. */
export function FolderPreview({ mark }: { mark: ReactNode }) {
  return (
    <span className="absolute top-7 left-1/2 h-26 w-36 -translate-x-1/2">
      <span className="bg-card/70 absolute top-0 left-0 h-8 w-16 rounded-t-xl" />
      <span className="bg-card/70 absolute inset-x-0 top-3 bottom-0 rounded-tr-xl" />
      {[
        "left-4 -rotate-3 group-hover/resource:-translate-x-7 group-hover/resource:-translate-y-3 group-hover/resource:-rotate-12",
        "right-4 rotate-3 group-hover/resource:translate-x-7 group-hover/resource:-translate-y-3 group-hover/resource:rotate-12",
      ].map((place) => (
        <span
          key={place}
          className={cn(
            "bg-card ring-foreground/6 absolute top-1 flex h-14 w-14 flex-col gap-2 rounded-lg p-2 ring-1",
            SPREAD,
            place,
          )}
        >
          <span className="h-1.5 w-6 rounded-full bg-(--tint)" />
          <span className="bg-accent h-1 w-full rounded-full" />
          <span className="bg-accent h-1 w-3/4 rounded-full" />
        </span>
      ))}
      <span className="bg-card ring-foreground/6 text-foreground absolute inset-x-0 top-10 bottom-0 grid place-items-center rounded-t-xl text-2xl font-semibold ring-1">
        {mark}
      </span>
    </span>
  );
}
