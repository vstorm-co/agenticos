"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import type { LucideIcon } from "lucide-react";
import { DatasetIcon } from "./dataset-chip";
import type { DatasetTone } from "./dataset-chip";
import { Badge } from "@/components/ui";

interface GradingCardProps {
  title: string;
  icon: LucideIcon;
  tone: DatasetTone;
  description: string;
  /** Whether this card holds a change not yet saved, which the tab's save bar saves. */
  dirty: boolean;
  tour?: string;
  children: ReactNode;
}

/** One part of a dataset's grading, marked while it holds a change not yet saved. */
export function GradingCard({
  title,
  description,
  dirty,
  tour,
  children,
  icon: Icon,
  tone,
}: GradingCardProps) {
  const t = useTranslations("datasets.scoring");
  return (
    <section className="bg-card flex min-w-0 flex-col overflow-hidden rounded-xl border">
      <header className="flex items-start gap-3 border-b p-(--card-pad)">
        <DatasetIcon tone={tone} icon={Icon} className="size-9" />
        <div className="min-w-0 flex-1 space-y-1">
          <h3 className="text-sm font-medium">{title}</h3>
          <p className="text-muted-foreground text-xs leading-relaxed">{description}</p>
        </div>
        {dirty && (
          <Badge variant="outline" className="font-normal">
            {t("unsaved")}
          </Badge>
        )}
      </header>
      <div className="flex-1 space-y-4 p-(--card-pad)" data-tour={tour}>
        {children}
      </div>
    </section>
  );
}
