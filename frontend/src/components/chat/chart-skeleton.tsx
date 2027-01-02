/** The bars a chart is drawn as until it is one. */
const BARS = ["45%", "62%", "38%", "74%", "56%", "88%"];

/**
 * A chart's card before the chart: while the agent is still making it, and while the
 * renderer is on its way. The same card at the same height, so the chart is drawn into
 * it rather than pushing the answer down. A `title` already known is written at once.
 */
export function ChartSkeleton({ title }: { title?: string }) {
  return (
    <div aria-busy className="bg-card overflow-hidden rounded-2xl border p-4 sm:p-5">
      <div className="mb-4 flex h-12 items-start">
        {title ? (
          <p className="text-foreground min-w-0 text-base font-medium">{title}</p>
        ) : (
          <span className="bg-foreground/10 mt-1 h-4 w-40 rounded-md" />
        )}
      </div>
      <div
        aria-hidden
        className="skeleton-sheen border-border relative flex h-[300px] items-end gap-[6%] overflow-hidden border-b px-[6%]"
      >
        {BARS.map((height) => (
          <span key={height} className="bg-foreground/6 flex-1 rounded-t" style={{ height }} />
        ))}
      </div>
    </div>
  );
}
