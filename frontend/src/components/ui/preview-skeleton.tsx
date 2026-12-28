import { cn } from "@/lib/utils";

/** One uninterrupted surface until the image or document is ready to paint. */
export function PreviewSkeleton({
  className,
  label,
  leaving = false,
}: {
  className?: string;
  /** Omit when the surrounding viewer already announces its loading state. */
  label?: string;
  leaving?: boolean;
}) {
  return (
    <div
      role={label ? "status" : undefined}
      aria-label={label}
      aria-busy={label ? true : undefined}
      aria-hidden={label ? undefined : true}
      data-preview-skeleton
      data-leaving={leaving || undefined}
      className={cn(
        "skeleton-sheen bg-muted pointer-events-none absolute inset-0 overflow-hidden rounded-lg transition-opacity duration-300 ease-out motion-reduce:transition-none",
        leaving && "opacity-0",
        className,
      )}
    />
  );
}
