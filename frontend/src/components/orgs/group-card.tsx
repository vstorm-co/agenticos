"use client";

import { RowActions } from "@/components/ui/row-actions";
import { Pencil, Trash2, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";

import { PersonFace } from "@/components/chat/person-face";
import { GroupIcon } from "@/components/groups/group-icon";
import { Button, ResourceCard, ResourceCardDescription, ResourceCardHeader } from "@/components/ui";
import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { PreviewBand } from "@/components/ui/preview-band";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import type { Group } from "@/types/groups";

/** How many faces fit the band before the count under it has to say the rest. */
const FACES = 4;

/**
 * One group in the grid: the people in it, then what it is for. Its name opens
 * the group; the count opens who is in it.
 */
export function GroupCard({
  group,
  canManage,
  onEdit,
  onDelete,
  onOpenMembers,
}: {
  group: Group;
  canManage: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onOpenMembers: () => void;
}) {
  const t = useTranslations("groups");
  const tc = useTranslations("common");
  const phone = usePhoneLayout();
  const members = (
    <Button
      variant="ghost"
      size="sm"
      className="max-md:h-11 md:-ms-2"
      onClick={onOpenMembers}
      aria-label={t("membersOf", { name: group.name })}
    >
      <Users aria-hidden className="size-4" />
      {t("memberCount", { count: group.member_count })}
    </Button>
  );
  const management = canManage && (
    <RowActions
      name={group.name}
      actions={[
        {
          key: "edit",
          label: tc("edit"),
          icon: Pencil,
          onSelect: onEdit,
        },
        {
          key: "remove",
          label: tc("remove"),
          icon: Trash2,
          destructive: true,
          onSelect: onDelete,
        },
      ]}
    />
  );

  if (phone) {
    return (
      <PhoneResourceRow
        name={group.name}
        href={ROUTES.GROUP_DETAIL(group.id)}
        avatar={<GroupIcon icon={group.icon} className="size-10 rounded-xl" />}
        actions={
          <>
            {members}
            {management}
          </>
        }
      />
    );
  }

  const people = group.first_members?.slice(0, FACES) ?? [];
  return (
    <ResourceCard className="min-h-52">
      <Link
        href={ROUTES.GROUP_DETAIL(group.id)}
        aria-label={group.name}
        className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
      />
      <PreviewBand tint={seedPastel(group.id)}>
        <span className="flex h-full items-center justify-center -space-x-3">
          {people.length > 0 ? (
            people.map((person) => (
              <PersonFace
                key={person.user_id}
                person={person}
                className="ring-card size-14 rounded-full text-lg ring-3"
              />
            ))
          ) : (
            <GroupIcon icon={group.icon} className="size-14 rounded-2xl [&_svg]:size-6" />
          )}
        </span>
      </PreviewBand>
      <ResourceCardHeader className="pointer-events-none">
        <p className="text-foreground line-clamp-2 text-base font-semibold break-words">
          {group.name}
        </p>
      </ResourceCardHeader>
      {group.description && (
        <ResourceCardDescription className="pointer-events-none mt-1.5 mb-0 line-clamp-2 flex-none">
          {group.description}
        </ResourceCardDescription>
      )}
      <div className="relative mt-auto flex items-center justify-between gap-2 pt-4">
        {members}
        {management}
      </div>
    </ResourceCard>
  );
}
