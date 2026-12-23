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
        "ring-foreground/15 absolute top-1.5 right-1.5 size-[9px] rounded-full ring-1",
        loud ? "bg-badge" : "bg-muted-foreground",
      )}
      aria-label={label}
    />
  ) : (
    <span
      role="img"
      className={cn(
        "inline-flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full px-1.5 text-xs font-semibold tabular-nums",
        loud ? "bg-badge text-badge-foreground" : "bg-foreground/15 text-foreground",
      )}
      aria-label={label}
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}
