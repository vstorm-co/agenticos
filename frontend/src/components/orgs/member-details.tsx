"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ForgetMemberMemory } from "@/components/memory/forget-member-memory";
import { DiscordBadge } from "@/components/orgs/discord-badge";
import { DirectoryBadge } from "@/components/orgs/directory-badge";
import { MemberAccountActivitySection } from "@/components/settings/account-activity";
import { MfaStatusBadge } from "@/components/settings/mfa-status-badge";
import {
  Badge,
  Button,
  ConfirmDialog,
  EntityAvatar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetClose,
} from "@/components/ui";
import { formatDate } from "@/lib/utils";
import type { OrganizationMember, OrgRole } from "@/types";

const ROLE_VARIANT: Record<OrgRole, "default" | "secondary" | "outline"> = {
  owner: "default",
  admin: "secondary",
  builder: "secondary",
  operator: "secondary",
  member: "outline",
  viewer: "outline",
};

export function MemberRoleBadge({ role }: { role: OrgRole }) {
  return (
    <Badge variant={ROLE_VARIANT[role]} className="capitalize">
      {role}
    </Badge>
  );
}

export function MemberRole({ member }: { member: OrganizationMember }) {
  const directory = useTranslations("directory");
  const discord = useTranslations("discordRoles");
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <MemberRoleBadge role={member.role} />
      {member.source === "directory" && <DirectoryBadge explanation={directory("memberHint")} />}
      {member.source === "discord" && <DiscordBadge explanation={discord("memberHint")} />}
    </div>
  );
}

export function MemberDetails({
  member,
  self,
  canManage,
  showMfa,
  activityOrganizationId,
  roles,
  onClose,
  onRoleChange,
  onRemove,
}: {
  member: OrganizationMember;
  self: boolean;
  canManage: boolean;
  showMfa: boolean;
  activityOrganizationId?: string;
  roles: readonly OrgRole[];
  onClose: () => void;
  onRoleChange: (role: OrgRole) => Promise<void>;
  onRemove: () => void;
}) {
  const t = useTranslations("pages.orgs");
  const common = useTranslations("common");
  const mfa = useTranslations("auth.mfa");
  const directory = useTranslations("directory");
  const discord = useTranslations("discordRoles");
  const locale = useLocale();
  const [nextRole, setNextRole] = useState<OrgRole | null>(null);
  const [saving, setSaving] = useState(false);
  const name = member.full_name || member.email;
  const canRemove = canManage && !self && member.role !== "owner";
  // A role grant must cover both the destination role and the member being edited.
  const canEditRole = canRemove && member.can_change_role && roles.length > 0;
  const syncHint =
    member.source === "directory"
      ? directory("memberHint")
      : member.source === "discord"
        ? discord("memberHint")
        : null;

  async function change(role: OrgRole) {
    setSaving(true);
    try {
      await onRoleChange(role);
    } finally {
      setSaving(false);
      setNextRole(null);
    }
  }

  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <SheetContent side="right" className="w-full sm:max-w-md">
        <SheetHeader>
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <EntityAvatar
              seed={member.user_id}
              name={name}
              imageSrc={`/api/users/avatar/${member.user_id}`}
              hasImage={!!member.avatar_url}
              colorSlot={member.avatar_color}
              className="size-10 shrink-0 text-xs"
              ariaHidden
            />
            <div className="min-w-0">
              <SheetTitle className="[overflow-wrap:anywhere]">{name}</SheetTitle>
              <p className="text-muted-foreground text-xs [overflow-wrap:anywhere]">
                {member.email}
              </p>
            </div>
          </div>
          <SheetClose onClick={onClose} />
        </SheetHeader>
        <div className="min-h-0 flex-1 space-y-6 overflow-auto px-5 pb-5">
          {/* Facts as rows on the sheet itself: a bordered card inside the sheet
              was a box in a box, and every row repeated its own padding. */}
          <dl aria-label={t("role2")} className="divide-border divide-y text-sm">
            <div className="flex min-h-12 flex-wrap items-center justify-between gap-3 py-2">
              <dt className="text-muted-foreground">{t("role2")}</dt>
              <dd>
                {canEditRole ? (
                  <Select
                    value={member.role}
                    disabled={saving}
                    onValueChange={(value) => {
                      const role = roles.find((item) => item === value && item !== member.role);
                      if (role) {
                        if (syncHint) setNextRole(role);
                        else void change(role);
                      }
                    }}
                  >
                    <SelectTrigger
                      className="w-36 capitalize"
                      aria-label={t("roleFor", { email: member.email })}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {!roles.includes(member.role) && (
                        <SelectItem value={member.role} disabled className="capitalize">
                          {member.role}
                        </SelectItem>
                      )}
                      {roles.map((role) => (
                        <SelectItem key={role} value={role} className="capitalize">
                          {role}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <MemberRole member={member} />
                )}
              </dd>
            </div>
            <div className="flex min-h-12 flex-wrap items-center justify-between gap-3 py-2">
              <dt className="text-muted-foreground">{t("joined")}</dt>
              <dd>{formatDate(member.joined_at, locale)}</dd>
            </div>
            <div className="flex min-h-12 flex-wrap items-center justify-between gap-3 py-2">
              <dt className="text-muted-foreground">{t("lastAction")}</dt>
              <dd>
                {member.last_action_at
                  ? formatDate(member.last_action_at, locale)
                  : t("noRecordedAction")}
              </dd>
            </div>
            {showMfa && (
              <div className="flex min-h-12 flex-wrap items-center justify-between gap-3 py-2">
                <dt className="text-muted-foreground">{mfa("columnHeading")}</dt>
                <dd>
                  <MfaStatusBadge
                    totp={member.totp_enabled}
                    oidcVerified={member.oidc_mfa_verified_at}
                  />
                </dd>
              </div>
            )}
          </dl>
          {activityOrganizationId && (
            <MemberAccountActivitySection
              organizationId={activityOrganizationId}
              memberId={member.user_id}
            />
          )}
        </div>
        {canManage && (
          <div className="border-border flex flex-wrap justify-end gap-2 border-t px-5 py-4">
            <ForgetMemberMemory userId={member.user_id} name={name} />
            {canRemove && (
              <Button variant="destructive" onClick={onRemove}>
                {common("removeNamed", { name })}
              </Button>
            )}
          </div>
        )}
      </SheetContent>
      <ConfirmDialog
        open={nextRole !== null}
        onOpenChange={(open) => {
          if (!open && !saving) setNextRole(null);
        }}
        title={t("roleFor", { email: member.email })}
        description={syncHint ?? undefined}
        confirmLabel={common("save")}
        loading={saving}
        onConfirm={async () => {
          if (nextRole && !saving) await change(nextRole);
        }}
      />
    </Sheet>
  );
}
