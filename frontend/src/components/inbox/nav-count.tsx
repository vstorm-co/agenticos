import { cn } from "@/lib/utils";

/** How much waits behind a menu entry: a number in the column, a dot on the rail. */
export function NavCount({
  count,
  label,
  collapsed,
  loud = false,
}: {
  count: number;
  label: string;
  collapsed: boolean;
  /** Something in it is for this person by name. */
  loud?: boolean;
}) {
  if (count === 0) return null;
  return collapsed ? (
    <span
      role="img"
      className={cn(
        "absolute top-1 right-1 h-1.5 w-1.5 rounded-full",
        loud ? "bg-foreground" : "bg-muted-foreground",
      )}
      aria-label={label}
    />
  ) : (
    <span
      role="img"
      className={cn(
        "shrink-0 text-xs font-medium tabular-nums",
        loud
          ? "bg-foreground text-background min-w-5 rounded-full px-1.5 py-px text-center"
          : "text-muted-foreground px-1",
      )}
      aria-label={label}
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}
