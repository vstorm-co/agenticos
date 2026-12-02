import type { ReactNode } from "react";
import { SectionHeading } from "@/components/ui/section-heading";

export function SettingsHeading({
  title,
  description,
  actions,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex shrink-0 flex-wrap items-start justify-between gap-x-4 gap-y-2">
      <SectionHeading title={title} description={description} />
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}
