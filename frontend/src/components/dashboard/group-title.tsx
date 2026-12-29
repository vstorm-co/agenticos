"use client";

import { ChevronsUpDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { GroupIcon } from "@/components/groups/group-icon";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui";
import type { Group } from "@/types/groups";

/** The group's name as the page title, and the way to another group's page. */
export function GroupTitle({
  group,
  groups,
  onChange,
}: {
  group: Group;
  groups: Group[];
  onChange: (groupId: string) => void;
}) {
  const t = useTranslations("dashboard.views");
  if (groups.length < 2) return group.name;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`${t("group.pick")}: ${group.name}`}
        className="focus-visible:ring-ring flex max-w-full items-center gap-2 rounded-lg outline-none focus-visible:ring-2"
      >
        <span className="truncate">{group.name}</span>
        <ChevronsUpDown className="text-muted-foreground size-4 shrink-0" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 min-w-56 overflow-y-auto">
        {groups.map((option) => (
          <DropdownMenuCheckboxItem
            key={option.id}
            checked={option.id === group.id}
            onSelect={() => onChange(option.id)}
          >
            <GroupIcon icon={option.icon} className="size-5 rounded-md [&_svg]:size-3" />
            {option.name}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
