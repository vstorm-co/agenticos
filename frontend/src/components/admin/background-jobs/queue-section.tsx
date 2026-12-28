import type { ReactNode } from "react";
import { NativeDisclosure } from "@/components/ui";

export function QueueSection({
  title,
  count,
  children,
}: {
  title: string;
  count?: string;
  children: ReactNode;
}) {
  return (
    <NativeDisclosure open className="group bg-card min-w-0 rounded-xl border">
      <summary className="hover:bg-foreground/4 flex list-none items-center gap-2 rounded-xl px-(--card-pad) py-3 group-open:rounded-b-none focus-visible:-outline-offset-2 [&::-webkit-details-marker]:hidden">
        <span className="text-sm font-semibold">{title}</span>
        {count && (
          <span className="text-muted-foreground ml-auto text-xs font-normal">{count}</span>
        )}
      </summary>
      <div className="min-w-0 overflow-hidden rounded-b-xl border-t">{children}</div>
    </NativeDisclosure>
  );
}
