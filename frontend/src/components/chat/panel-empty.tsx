import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";

/** A side panel with nothing in it yet: what goes there, and the way to start. */
export function PanelEmpty({
  icon,
  title,
  children,
  action,
}: {
  icon: LucideIcon;
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-2 py-8 text-center">
      <EmptyIllustration icon={icon} className="mb-2" />
      <h3 className="text-sm font-semibold">{title}</h3>
      <p className="text-muted-foreground mt-1.5 max-w-xs text-sm leading-relaxed text-pretty">
        {children}
      </p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
