"use client";

import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select";

interface SectionOption {
  id: string;
  label: string;
  icon: LucideIcon;
  attention?: string;
}

export function SectionPicker({
  label,
  active,
  sections,
  onChange,
  className,
}: {
  label: string;
  active: string;
  sections: readonly SectionOption[];
  onChange: (id: string) => void;
  className?: string;
}) {
  return (
    <Select value={active} onValueChange={onChange}>
      <SelectTrigger
        aria-label={label}
        className={cn("bg-control h-11 min-w-0 rounded-full border-transparent px-4", className)}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {sections.map(({ id, label, icon: Icon, attention }) => (
          <SelectItem
            key={id}
            value={id}
            textValue={label}
            aria-label={label}
            aria-description={attention}
          >
            <span className="flex min-w-0 items-center gap-2">
              <Icon className="text-muted-foreground size-4 shrink-0" aria-hidden />
              <span className="min-w-0 truncate">{label}</span>
              {attention && (
                <>
                  <span className="bg-warning size-1.5 shrink-0 rounded-full" aria-hidden />
                  <span className="sr-only">{attention}</span>
                </>
              )}
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
