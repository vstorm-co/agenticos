import { McpServerIcon } from "./mcp-server-icon";
import type { McpServerRow } from "@/lib/mcp-servers";
import { cn } from "@/lib/utils";

/** The server's mark on a white tile, as its card draws it. */
export function ServerMark({ row, className }: { row: McpServerRow; className?: string }) {
  return (
    <span
      className={cn(
        "border-foreground/10 grid shrink-0 place-items-center rounded-xl border bg-white",
        className,
      )}
    >
      <McpServerIcon
        icon={row.entry?.icon ?? null}
        category={row.category}
        name={row.name}
        url={row.url}
        className="size-[60%] text-neutral-900"
      />
    </span>
  );
}
