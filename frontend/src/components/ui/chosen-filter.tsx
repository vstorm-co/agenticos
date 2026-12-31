import type { ReactNode } from "react";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * One filter a list is narrowed by, named in its toolbar, and the way to take it off.
 *
 * For a toolbar that folds its filters away: a narrowed list looks like the whole of it
 * as long as nothing on screen names what narrows it.
 */
export function ChosenFilter({
  name,
  icon,
  onRemove,
  className,
}: {
  name: string;
  icon?: ReactNode;
  onRemove: () => void;
  className?: string;
}) {
  const t = useTranslations("groups.filter");
  return (
    <Button
      variant="secondary"
      size="sm"
      className={cn("h-9 max-w-full min-w-0 gap-1.5", className)}
      aria-label={t("remove", { name })}
      title={name}
      onClick={onRemove}
    >
      {icon}
      <span className="truncate">{name}</span>
      <X className="size-3.5 shrink-0" aria-hidden />
    </Button>
  );
}
