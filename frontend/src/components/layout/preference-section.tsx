"use client";

import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import {
  DropdownMenuItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu";

export type SectionProps = { expanded: boolean; toggle: () => void };

/** A second column cannot fit beside the account menu on a phone. */
export function PreferenceSection({
  expanded,
  toggle,
  trigger,
  width,
  children,
}: SectionProps & {
  trigger: ReactNode;
  width: string;
  children: ReactNode;
}) {
  const phone = usePhoneLayout();
  if (!phone)
    return (
      <DropdownMenuSub>
        <DropdownMenuSubTrigger className="gap-2">{trigger}</DropdownMenuSubTrigger>
        <DropdownMenuSubContent className={width}>{children}</DropdownMenuSubContent>
      </DropdownMenuSub>
    );
  return (
    <>
      <DropdownMenuItem
        aria-expanded={expanded}
        className="gap-2"
        onSelect={(event) => {
          event.preventDefault();
          toggle();
        }}
      >
        {trigger}
        <ChevronDown aria-hidden className={expanded ? "rotate-180" : undefined} />
      </DropdownMenuItem>
      {expanded && <div className="bg-muted my-1 rounded-xl p-1">{children}</div>}
    </>
  );
}
