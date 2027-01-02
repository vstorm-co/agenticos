import type { ReactNode } from "react";

import { Label } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";

/** One limit on an agent's run, a row among the other rules it runs by. */
export function LimitRow({
  title,
  help,
  htmlFor,
  children,
}: {
  title: string;
  help: string;
  htmlFor: string;
  children: ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <div className="flex min-w-0 items-center gap-1">
        <Label htmlFor={htmlFor}>{title}</Label>
        <ContextHelp>{help}</ContextHelp>
      </div>
      <div className="w-24 shrink-0">{children}</div>
    </div>
  );
}
