"use client";

import { useState } from "react";
import { Crown, UserMinus } from "lucide-react";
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
  DetailAction,
  DetailActions,
  DetailList,
  DetailRow,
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
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { formatDate } from "@/lib/utils";
import { heldRoleKey } from "@/lib/assignable-roles";
import type { OrganizationMember, OrgRole } from "@/types";

const ROLE_VARIANT: Record<OrgRole, "default" | "secondary" | "outline"> = {
  owner: "default",
  admin: "secondary",
  builder: "secondary",
  operator: "secondary",
  member: "outline",
  viewer: "outline",
  custom: "secondary",
};

export function MemberRoleBadge({ role, name }: { role: OrgRole; name?: string | null }) {
  return (
    <Badge variant={ROLE_VARIANT[role]} className="capitalize">
      {name ?? role}
    </Badge>
  );
}

export function MemberRole({ member }: { member: OrganizationMember }) {
  const directory = useTranslations("directory");
  const discord = useTranslations("discordRoles");
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <MemberRoleBadge role={member.role} name={member.custom_role_name} />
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
  roleLabel,
  onClose,
  onRoleChange,
  onRemove,
  onTransfer,
}: {
  member: OrganizationMember;
  self: boolean;
  canManage: boolean;
  showMfa: boolean;
  activityOrganizationId?: string;
  roles: readonly string[];
  roleLabel: (key: string) => string;
  onClose: () => void;
  onRoleChange: (role: string) => Promise<void>;
  onRemove: () => void;
  onTransfer?: () => Promise<boolean>;
}) {
  const t = useTranslations("pages.orgs");
  const common = useTranslations("common");
  const nav = useTranslations("nav");
  const admin = useTranslations("admin");
  const memory = useTranslations("memory");
  const mfa = useTranslations("auth.mfa");
  const directory = useTranslations("directory");
  const discord = useTranslations("discordRoles");
  const locale = useLocale();
  const [nextRole, setNextRole] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [transferring, setTransferring] = useState(false);
  const name = member.full_name || member.email;
  const currentRole = heldRoleKey(member);
  const canRemove = canManage && !self && member.role !== "owner";
  // A role grant must cover both the destination role and the member being edited.
  const canEditRole = canRemove && member.can_change_role && roles.length > 0;
  const syncHint =
    member.source === "directory"
      ? directory("memberHint")
      : member.source === "discord"
        ? discord("memberHint")
        : null;

  async function change(role: string) {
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
      {/* The admin user drawer's dialect (#3959): header on the card colour,
          the facts as rows in one card, and the account actions on a tab of
          their own, each beside the sentence that says what it does. */}
      <SheetContent side="right" className="bg-background w-full sm:max-w-xl">
        <SheetHeader className="bg-card px-5 py-4">
          <SheetTitle className="flex min-w-0 items-center gap-3 text-base">
            <EntityAvatar
              seed={member.user_id}
              name={name}
              imageSrc={`/api/users/avatar/${member.user_id}`}
              hasImage={!!member.avatar_url}
              colorSlot={member.avatar_color}
              className="size-10 shrink-0 text-sm"
              ariaHidden
            />
            <span className="min-w-0">
              <span className="text-foreground block truncate">{name}</span>
              <span className="text-muted-foreground block truncate text-xs font-normal">
                {member.email}
              </span>
            </span>
          </SheetTitle>
          <SheetClose onClick={onClose} />
        </SheetHeader>
        <Tabs defaultValue="overview" className="flex min-h-0 flex-1 flex-col">
          {canManage && (
            <TabsList aria-label={name} className="shrink-0 px-4 sm:px-5">
              <TabsTrigger value="overview">{nav("overview")}</TabsTrigger>
              <TabsTrigger value="actions">{admin("accountActions")}</TabsTrigger>
            </TabsList>
          )}
          <TabsContent
            value="overview"
            className="mt-0 min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4 sm:p-5"
          >
            <DetailList label={t("role2")}>
              <DetailRow label={t("role2")}>
                {canEditRole ? (
                  <Select
                    value={currentRole}
                    disabled={saving}
                    onValueChange={(value) => {
                      const role = roles.find((item) => item === value && item !== currentRole);
                      if (role) {
                        if (syncHint) setNextRole(role);
                        else void change(role);
                      }
                    }}
                  >
                    <SelectTrigger
                      className="h-8 w-36 text-xs capitalize"
                      aria-label={t("roleFor", { email: member.email })}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {!roles.includes(currentRole) && (
                        <SelectItem value={currentRole} disabled className="capitalize">
                          {member.custom_role_name ?? member.role}
                        </SelectItem>
                      )}
                      {roles.map((role) => (
                        <SelectItem key={role} value={role} className="capitalize">
                          {roleLabel(role)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <MemberRole member={member} />
                )}
              </DetailRow>
              <DetailRow label={t("joined")}>{formatDate(member.joined_at, locale)}</DetailRow>
              <DetailRow label={t("lastAction")}>
                {member.last_action_at
                  ? formatDate(member.last_action_at, locale)
                  : t("noRecordedAction")}
              </DetailRow>
              {showMfa && (
                <DetailRow label={mfa("columnHeading")}>
                  <MfaStatusBadge
                    totp={member.totp_enabled}
                    oidcVerified={member.oidc_mfa_verified_at}
                  />
                </DetailRow>
              )}
            </DetailList>
            {activityOrganizationId && (
              <MemberAccountActivitySection
                organizationId={activityOrganizationId}
                memberId={member.user_id}
              />
            )}
          </TabsContent>
          {canManage && (
            <TabsContent
              value="actions"
              className="mt-0 min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4 sm:p-5"
            >
              <DetailActions>
                <DetailAction description={memory("forgetMemberConfirm", { name })}>
                  <ForgetMemberMemory userId={member.user_id} name={name} />
                </DetailAction>
                {canRemove && onTransfer && (
                  <DetailAction description={t("transferOwnershipHint", { email: member.email })}>
                    <Button variant="outline" size="sm" onClick={() => setTransferring(true)}>
                      <Crown aria-hidden />
                      {t("transferOwnershipNamed", { name })}
                    </Button>
                  </DetailAction>
                )}
                {canRemove && (
                  <DetailAction description={t("removeMemberHint", { name })}>
                    <Button variant="destructive-ghost" size="sm" onClick={onRemove}>
                      <UserMinus aria-hidden />
                      {t("removeFromOrganization")}
                    </Button>
                  </DetailAction>
                )}
              </DetailActions>
            </TabsContent>
          )}
        </Tabs>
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
      {canRemove && onTransfer && (
        <ConfirmDialog
          open={transferring}
          onOpenChange={setTransferring}
          title={t("transferOwnershipConfirm", { name })}
          description={t("transferOwnershipHint", { email: member.email })}
          confirmLabel={t("transferOwnership")}
          loading={saving}
          destructive
          onConfirm={async () => {
            setSaving(true);
            try {
              if (await onTransfer()) onClose();
            } finally {
              setSaving(false);
            }
          }}
        />
      )}
    </Sheet>
  );
}
