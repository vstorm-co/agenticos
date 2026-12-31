"use client";

import { Skeleton } from "@/components/ui/skeleton";

import { Users, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { GroupIcon } from "@/components/groups/group-icon";
import {
  Button,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useGroups } from "@/hooks";
import { useOrgStore } from "@/stores";
import type { Group } from "@/types/groups";

/** Stands for "every group" in the select, which a group id never is. */
const EVERY = "every";

/**
 * Group a resource list by department (#2124).
 *
 * A group is already who a skill, a context file, a knowledge base or an app
 * reaches (#2072), so a page is grouped by narrowing it to what one group was
 * given - not by a second hierarchy that would have to agree with the first.
 * Absent while the organization has no groups, unless a filter is on, so it
 * can be taken off again.
 */
export function GroupFilter({
  value,
  onChange,
}: {
  value: string | null;
  onChange: (groupId: string | null) => void;
}) {
  const t = useTranslations("groups.filter");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { groups, isLoading } = useGroups(orgId);
  if (isLoading) return <Skeleton aria-hidden className="h-8 w-full sm:w-48" />;
  if (groups.length === 0 && value === null) return null;
  return (
    <Select value={value ?? EVERY} onValueChange={(next) => onChange(next === EVERY ? null : next)}>
      <SelectTrigger
        size="sm"
        className="w-full sm:w-48"
        aria-label={t("label")}
        data-tour="group-filter"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={EVERY}>{t("every")}</SelectItem>
        {groups.map((group) => (
          <SelectItem key={group.id} value={group.id}>
            <span className="flex min-w-0 items-center gap-2">
              <GroupIcon icon={group.icon} className="text-muted-foreground size-4 shrink-0" />
              <span className="truncate">{group.name}</span>
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/**
 * The one group a list is narrowed to, and the way back to every group.
 *
 * For a toolbar that folds its filters away: a list holding one group's rows
 * looks like the whole of it as long as nothing on screen names the group.
 */
export function ChosenGroup({ groupId, onRemove }: { groupId: string; onRemove: () => void }) {
  const t = useTranslations("groups.filter");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { groups, isLoading } = useGroups(orgId);
  if (isLoading) return <Skeleton aria-hidden className="h-9 w-28" />;
  const group = groups.find((entry) => entry.id === groupId);
  const name = group?.name ?? t("unknown");
  return (
    <Button
      variant="secondary"
      size="sm"
      className="h-9 max-w-48 min-w-0 gap-1.5"
      aria-label={t("remove", { name })}
      title={name}
      onClick={onRemove}
    >
      <GroupIcon icon={group?.icon ?? null} className="text-muted-foreground size-4 shrink-0" />
      <span className="truncate">{name}</span>
      <X className="size-3.5 shrink-0" aria-hidden />
    </Button>
  );
}

/**
 * A list narrowed to one group, with nothing in it.
 *
 * Not the page's own "nothing yet": the organization may hold plenty, and none
 * of it was given to this group - which is said, with where to give it some.
 */
export function NothingSharedWithGroup({ groupId }: { groupId: string }) {
  const t = useTranslations("groups.filter");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const { groups } = useGroups(orgId);
  const group: Group | undefined = groups.find((entry) => entry.id === groupId);
  return (
    <ListCardEmpty
      icon={Users}
      title={t("nothingShared", { name: group?.name ?? "" })}
      description={t("nothingSharedHint")}
    />
  );
}
