import { cn } from "@/lib/utils";

/** Something waits behind a menu entry: a blinking dot, its number in the label and on hover. */
export function NavCount({
  count,
  label,
  collapsed,
  loud = false,
}: {
  count: number;
  label: string;
  /** On the rail the dot sits on the icon's corner; in the column at the row's end. */
  collapsed: boolean;
  /** Something in it is for this person by name. */
  loud?: boolean;
}) {
  if (count === 0) return null;
  return (
    <span
      role="img"
      title={label}
      className={cn(
        "size-[9px] shrink-0 rounded-full motion-safe:animate-pulse",
        collapsed ? "ring-foreground/15 absolute top-1.5 right-1.5 ring-1" : "me-1",
        loud ? "bg-badge" : "bg-muted-foreground",
      )}
      aria-label={label}
    />
  );
}
