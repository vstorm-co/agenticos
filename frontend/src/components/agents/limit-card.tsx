import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Label } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";

/** One limit on an agent's run, its field labelled by the card's own title. */
export function LimitCard({
  icon: Icon,
  title,
  help,
  htmlFor,
  children,
}: {
  icon: LucideIcon;
  title: string;
  help: string;
  htmlFor: string;
  children: ReactNode;
}) {
  return (
    <div className="bg-card space-y-4 rounded-2xl border p-5">
      <span
        aria-hidden
        className="bg-foreground/6 text-muted-foreground grid size-9 place-items-center rounded-lg"
      >
        <Icon className="size-4.5" />
      </span>
      <div className="flex items-center gap-1">
        <Label htmlFor={htmlFor} className="font-semibold">
          {title}
        </Label>
        <ContextHelp>{help}</ContextHelp>
      </div>
      {children}
    </div>
  );
}
