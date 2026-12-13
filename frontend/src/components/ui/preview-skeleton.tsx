import { cn } from "@/lib/utils";

/**
 * Reserves a preview's footprint while it loads; its pulse settles even if the
 * renderer is slow. `live` keeps a light passing over it for as
 * long as what it stands for is still being made, rather than pulsing twice and
 * going still; `leaving` fades it out over what has arrived.
 */
export function PreviewSkeleton({
  className,
  live = false,
  leaving = false,
}: {
  className?: string;
  live?: boolean;
  leaving?: boolean;
}) {
  return (
    <div
      aria-hidden
      data-preview-skeleton
      data-leaving={leaving || undefined}
      className={cn(
        "bg-background absolute inset-0 overflow-hidden rounded-lg p-4 transition-opacity duration-300 ease-out motion-reduce:transition-none",
        live
          ? "skeleton-sheen"
          : "motion-safe:animate-pulse motion-safe:[animation-iteration-count:2]",
        leaving && "pointer-events-none opacity-0",
        className,
      )}
    >
      <div className="bg-muted h-2.5 w-2/5 rounded" />
      <div className="bg-muted mt-3 h-2 w-3/5 rounded" />
      <div className="mt-5 grid h-3/5 grid-cols-3 gap-3">
        <div className="bg-muted/60 rounded-md" />
        <div className="bg-muted/60 rounded-md" />
        <div className="bg-muted/60 rounded-md" />
      </div>
    </div>
  );
}
