"use client";

import type { MouseEvent, ReactNode } from "react";
import { useTranslations } from "next-intl";

import { PersonCard } from "@/components/people/person-card";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";

// A face often sits in a row that opens something when clicked, and React
// carries a click out of the portal to that row: the card keeps its own clicks.
const keepClick = (event: MouseEvent) => event.stopPropagation();

/**
 * A person's face that opens their card (#3902).
 *
 * Only for a member who may see the directory, as `GET /people` asks for
 * `members:view`; for anyone else the face stays a picture. The card is read
 * when it opens, not when the face is drawn.
 */
export function PersonCardTrigger({
  userId,
  name,
  describedBy,
  className,
  children,
}: {
  userId: string;
  name: string;
  /** The id of what else to read out with the face, such as whether they can be reached. */
  describedBy?: string;
  className?: string;
  children: ReactNode;
}) {
  const t = useTranslations("personCard");
  const { can } = usePermissions();
  if (!can(Perm.membersView)) return children;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={t("show", { name })}
          aria-describedby={describedBy}
          onClick={keepClick}
          className={cn(
            "focus-visible:ring-ring relative inline-flex shrink-0 rounded-full outline-none focus-visible:ring-2",
            className,
          )}
        >
          {children}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        collisionPadding={12}
        sideOffset={8}
        className="w-80"
        onClick={keepClick}
      >
        <PersonCard userId={userId} />
      </PopoverContent>
    </Popover>
  );
}
