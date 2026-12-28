"use client";
import { ListFilters } from "@/components/ui/list-filters";
import { PhoneResourceRow } from "@/components/ui/phone-resource-row";

import { OnboardingStatusCell } from "@/components/onboarding/onboarding-status-cell";

import { use, useEffect, useMemo, useState } from "react";
import { ChevronRight, Link2, MailPlus, Plus, UserPlus, Users } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { ErrorState } from "@/components/states";
import {
  InviteLinkDialog,
  InviteMemberDialog,
  OrgAgentsPerChat,
  OrgApprovalWaiver,
  OrgRoutineTrust,
  OrgAssistant,
  OrgHousekeeping,
  OrgKeyAutoRevoke,
  OrgPublicAttribution,
  OrgPublicLiveData,
  OrgProactivity,
  OrgSystemAgents,
  OrgSpendingLimit,
  OrgVoiceSettings,
} from "@/components/teams";
import { useTenantId } from "@/hooks/use-organizations";
import { DeleteOrganizationAction } from "@/components/orgs/delete-organization-action";
import { useOrganizationSettings } from "@/components/orgs/organization-settings-layout";
import { MemberDetails, MemberRole, MemberRoleBadge } from "@/components/orgs/member-details";
import {
  Badge,
  Button,
  DataTable,
  ConfirmDialog,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  EntityAvatar,
  ListCard,
  SearchInput,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  type Column,
} from "@/components/ui";
import {
  useAssignableRoles,
  useRoleLabel,
  useAuth,
  useInvitations,
  useMembers,
  usePermissions,
  useRoleCatalog,
} from "@/hooks";
import { Perm } from "@/types/permissions";
import { heldRoleKey } from "@/lib/assignable-roles";
import type { OrganizationMember } from "@/types";
import { formatDate } from "@/lib/utils";
import { ModelsToReview } from "@/components/agents/model-review";
import { OrgAttachmentReader } from "@/components/teams/org-attachment-reader";
import { OrgChatHomeSettings } from "@/components/teams/org-chat-home-settings";
import { OrgCurrency } from "@/components/teams/org-currency";
import { MfaStatusBadge } from "@/components/settings/mfa-status-badge";
import { MemberReviewBadge } from "@/components/housekeeping/member-review-badge";
import { OrgMfaPolicy } from "@/components/teams/org-mfa-policy";
import { MemberAccountActivitySection } from "@/components/settings/account-activity";
import { ContentReportsSection } from "@/components/orgs/content-reports-section";
import { SectionCard } from "@/components/settings/settings-section";
import { SettingsDrafts } from "@/components/settings/settings-drafts";

interface PageProps {
  params: Promise<{ id: string }>;
}

/** A label over a run of cards on one tab, quieter than the cards' own titles. */
const GROUP_HEADING = "text-muted-foreground pt-2 text-[13px] font-medium first:pt-0";

import { useLocale, useTranslations } from "next-intl";
export default function OrgMembersPage({ params }: PageProps) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("pages.orgs");
  const tAdmin = useTranslations("pages.admin");
  const mfa = useTranslations("auth.mfa");
  const onboarding = useTranslations("onboardingStatus");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { id } = use(params);
  const { user } = useAuth();
  const tenantId = useTenantId();
  const {
    can,
    role,
    isLoaded,
    isLoading: permissionsLoading,
    error: permissionsError,
  } = usePermissions();
  const canView = tenantId === id && isLoaded && can(Perm.membersView);
  const canManage = tenantId === id && isLoaded && can(Perm.membersManage);
  const { members, isLoading, error, fetchMembers, changeRole, removeMember, transferOwnership } =
    useMembers(canView ? id : "");
  const { invitations, fetchInvitations, revokeInvitation } = useInvitations(canManage ? id : "");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const memberDetails = members.find((member) => member.user_id === selectedId);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [removing, setRemoving] = useState<OrganizationMember | null>(null);
  const [removingBusy, setRemovingBusy] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [memberQuery, setMemberQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");

  useEffect(() => {
    fetchMembers();
    fetchInvitations();
  }, [fetchMembers, fetchInvitations]);

  const assignable = useAssignableRoles();
  const roleLabel = useRoleLabel();
  // Every row's role control is derived from the catalog, so a catalog that
  // never arrived leaves the table showing labels - the same pixels a Viewer
  // sees, and a different fact. Said, above the table (#1028).
  const { error: rolesError } = useRoleCatalog();
  // Derived from the server's permission catalog rather than a role-name check,
  // so adding a role that may manage members needs no change here.
  const canSettings = can(Perm.orgSettings);
  const canSeeMemberActivity = tenantId === id && can(Perm.auditRead);
  const reviewsMembers = tenantId === id && canManage;
  const { org, tab, tabParam, canConfigureAssistant, canSystemServices, canAssistantSettings } =
    useOrganizationSettings();
  // Deployment admins can manage members, but only the actual Owner can transfer.
  const canTransfer =
    canManage &&
    role === "owner" &&
    !!user &&
    !user.impersonation &&
    org?.id === id &&
    !org.is_personal;
  const visibleMembers = members.filter((member) => {
    const needle = memberQuery.trim().toLocaleLowerCase(locale);
    return (
      (roleFilter === "all" || heldRoleKey(member) === roleFilter) &&
      `${member.full_name ?? ""} ${member.email}`.toLocaleLowerCase(locale).includes(needle)
    );
  });
  const pendingInvitations = invitations.filter((i) => i.status === "pending");

  const showMfaStatus = canSettings === true;
  const columns = useMemo<Column<OrganizationMember>[]>(() => {
    const cols: Column<OrganizationMember>[] = [
      {
        key: "member",
        className: "pl-5 @max-md/table:w-full @max-md/table:pe-14 @max-md/table:pb-1",
        header: t("member"),
        cell: (m) => {
          const isSelf = m.user_id === user?.id;
          return (
            <div className="flex min-w-0 items-center gap-3">
              <EntityAvatar
                seed={m.user_id}
                name={m.full_name || m.email}
                imageSrc={`/api/users/avatar/${m.user_id}`}
                hasImage={!!m.avatar_url}
                colorSlot={m.avatar_color}
                className="h-8 w-8 shrink-0 text-[11px]"
                ariaHidden
              />
              <div className="max-w-28 min-w-0 sm:max-w-xs @max-md/table:max-w-none">
                <p className="text-foreground truncate text-sm font-medium">
                  {m.full_name || m.email.split("@")[0]}
                  {isSelf && <span className="text-muted-foreground font-normal"> {t("you")}</span>}
                </p>
                <p className="text-muted-foreground truncate text-xs" title={m.email}>
                  {m.email}
                </p>
                {m.is_app_admin && (
                  <Badge
                    variant="outline"
                    title={t("deploymentAdminHint")}
                    className="text-muted-foreground mt-1 max-w-full font-normal whitespace-normal"
                  >
                    <span>{tAdmin("app")}</span>
                    <span className="sr-only">{t("deploymentAdminHint")}</span>
                  </Badge>
                )}
              </div>
            </div>
          );
        },
      },
      {
        key: "role",
        header: t("role2"),
        className: "@max-md/table:flex-1 @max-md/table:pl-5 @max-md/table:pt-1",
        cell: (member) => <MemberRole member={member} />,
      },
      {
        key: "onboarding",
        header: onboarding("header"),
        cell: (member) => (
          <OnboardingStatusCell
            completed_at={member.onboarding_completed_at}
            current_step={member.onboarding_current_step}
            updated_at={member.onboarding_updated_at}
          />
        ),
      },
      {
        key: "lastAction",
        header: <span title={t("lastActionHint")}>{t("lastAction")}</span>,
        cell: (member) => (
          <div>
            <span
              className="text-muted-foreground text-sm"
              title={
                member.last_action_at
                  ? new Date(member.last_action_at).toLocaleString(locale)
                  : t("noRecordedAction")
              }
            >
              {member.last_action_at ? formatDate(member.last_action_at, locale) : "—"}
            </span>
            {reviewsMembers && <MemberReviewBadge membershipId={member.id} />}
          </div>
        ),
      },
    ];

    if (showMfaStatus) {
      cols.push({
        key: "mfa",
        header: mfa("columnHeading"),
        cell: (m) => <MfaStatusBadge totp={m.totp_enabled} oidcVerified={m.oidc_mfa_verified_at} />,
      });
    }

    cols.push({
      key: "actions",
      header: "",
      align: "right",
      className:
        "w-0 pr-5 @max-md/table:absolute @max-md/table:end-2 @max-md/table:top-2 @max-md/table:w-auto @max-md/table:p-0",
      cell: (member) => (
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setSelectedId(member.user_id)}
          aria-label={t("memberDetails", { name: member.full_name || member.email })}
        >
          <ChevronRight className="rtl:rotate-180" aria-hidden />
        </Button>
      ),
    });

    return cols;
  }, [showMfaStatus, mfa, user?.id, t, tAdmin, locale, onboarding, reviewsMembers]);

  if (tab === "members" && permissionsError)
    return <ErrorState description={getErrorMessage(permissionsError, tErrors)} />;

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <section
        hidden={tab !== "members" || (!canView && !permissionsLoading)}
        aria-label={t("members")}
        className="flex min-h-0 min-w-0 flex-1 flex-col gap-4"
      >
        {/* The table draws its own skeleton from the same column definitions, so
          the header and every column width are already right while it loads -
          a stand-in list could only approximate them. The shared list card
          keeps the page's shape whether it is empty, loading or full. */}
        <ListCard
          fill
          data-tour="org-members"
          title={t("membersCard")}
          namedByPage
          action={
            canManage && (
              <>
                {/* The same two invitation options share one add button on phones. */}
                <Button
                  variant="outline"
                  className="max-md:hidden"
                  onClick={() => setLinkOpen(true)}
                >
                  <Link2 aria-hidden />
                  {t("inviteLink")}
                </Button>
                <Button className="max-md:hidden" onClick={() => setInviteOpen(true)}>
                  <UserPlus aria-hidden />
                  {t("inviteTeammate")}
                </Button>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      data-phone-create
                      type="button"
                      size="icon"
                      className="md:hidden"
                      aria-label={t("inviteTeammate")}
                    >
                      <Plus aria-hidden />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent data-phone-actions align="end">
                    <DropdownMenuItem onSelect={() => setInviteOpen(true)}>
                      <UserPlus aria-hidden />
                      {t("inviteTeammate")}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => setLinkOpen(true)}>
                      <Link2 aria-hidden />
                      {t("inviteLink")}
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </>
            )
          }
          controls={
            <div data-phone-search className="flex min-w-0 flex-1 items-center gap-2 md:contents">
              <SearchInput
                className="min-w-0 max-md:flex-1"
                value={memberQuery}
                onChange={setMemberQuery}
                placeholder={t("searchMembers")}
              />
              <ListFilters
                compact
                mobilePopover
                active={0}
                desktopInline={{
                  active: Number(roleFilter !== "all"),
                  controls: (
                    <Select value={roleFilter} onValueChange={setRoleFilter}>
                      <SelectTrigger
                        className="w-auto min-w-36 capitalize"
                        aria-label={t("filterRole")}
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">{t("allRoles")}</SelectItem>
                        {Array.from(new Set(members.map(heldRoleKey)))
                          .sort()
                          .map((role) => (
                            <SelectItem key={role} value={role} className="capitalize">
                              {roleLabel(role)}
                            </SelectItem>
                          ))}
                      </SelectContent>
                    </Select>
                  ),
                }}
              >
                {null}
              </ListFilters>
            </div>
          }
          counted={
            isLoading || permissionsLoading || error
              ? null
              : t("memberCount", { count: visibleMembers.length })
          }
          contentClassName="p-0"
        >
          {rolesError && !error && (
            <p className="text-destructive px-5 pt-4 text-sm">{t("rolesUnavailable")}</p>
          )}
          {error ? (
            // Every organization has at least its owner, so "no members yet"
            // over a failed read is a sentence that cannot be true (#32).
            <ErrorState description={getErrorMessage(error, tErrors)} className="m-5" />
          ) : !isLoading && !permissionsLoading && members.length === 0 ? (
            <ListCardEmpty
              icon={Users}
              title={t("noMembersYet")}
              description={t("inviteTeammatesByEmail")}
              cta={
                canManage
                  ? { label: t("inviteTeammate"), onClick: () => setInviteOpen(true) }
                  : undefined
              }
            />
          ) : (
            <DataTable<OrganizationMember>
              fillHeight
              clientPagination
              stackOnNarrow
              columns={columns}
              phoneRow={(member) => (
                <PhoneResourceRow
                  name={member.full_name || member.email}
                  label={t("memberDetails", { name: member.full_name || member.email })}
                  subtitle={[member.user_id === user?.id && t("you"), member.role]
                    .filter(Boolean)
                    .join(" · ")}
                  avatar={
                    <EntityAvatar
                      seed={member.user_id}
                      name={member.full_name || member.email}
                      imageSrc={`/api/users/avatar/${member.user_id}`}
                      hasImage={!!member.avatar_url}
                      colorSlot={member.avatar_color}
                      className="size-10 shrink-0 text-sm"
                      ariaHidden
                    />
                  }
                  aria-haspopup="dialog"
                  onOpen={() => setSelectedId(member.user_id)}
                />
              )}
              rows={visibleMembers}
              // Keep the 2FA column stable while the organization permissions load.
              loading={isLoading || permissionsLoading}
              skeletonRows={4}
              getRowKey={(m) => m.id}
              empty={t("noMatchingMembers")}
              className="rounded-none border-0 bg-transparent [&_tbody>tr]:relative"
            />
          )}
        </ListCard>

        {pendingInvitations.length > 0 && (
          <SectionCard
            framed
            className="shrink-0"
            title={t("pendingInvitations")}
            description={t("waitingOnResponse", { count: pendingInvitations.length })}
            contentClassName="px-0 pb-1"
          >
            <ul className="divide-border border-border max-h-52 divide-y overflow-auto border-t">
              {pendingInvitations.map((inv) => (
                <li
                  key={inv.id}
                  className="flex flex-wrap items-center gap-3 px-(--card-pad) py-3.5"
                >
                  <span className="bg-muted text-muted-foreground inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
                    <MailPlus className="h-4 w-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-foreground truncate text-sm font-medium">
                      {inv.email ?? t("shareableLink")}
                    </p>
                    <p className="text-muted-foreground mt-0.5 truncate text-[13px]">
                      {/* A link is not waiting on one person, so "invited" is the
                        wrong word for it and its limits are what matter. */}
                      {inv.email === null ? (
                        <>
                          {/* The sum, because that is what the ceiling compares:
                            registering through a link spends a use, since joining
                            needs a session and happens later. */}
                          {t("usedOfMax", {
                            used: (inv.used_count ?? 0) + (inv.reserved_count ?? 0),
                            max: inv.max_uses ?? "∞",
                          })}
                          {inv.reserved_count ? (
                            <> · {t("awaitingSignup", { count: inv.reserved_count })}</>
                          ) : null}
                          {inv.email_domain && (
                            <> · {t("domainOnly", { domain: inv.email_domain })}</>
                          )}
                        </>
                      ) : (
                        <>{t("invitedOn", { date: formatDate(inv.created_at, locale) })}</>
                      )}
                      {inv.expires_at && (
                        <> · {t("expiresOn", { date: formatDate(inv.expires_at, locale) })}</>
                      )}
                    </p>
                  </div>
                  <MemberRoleBadge role={inv.role} name={inv.custom_role_name} />
                  {canManage && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-muted-foreground hover:text-destructive"
                      onClick={() => revokeInvitation(inv.id)}
                    >
                      {t("revoke")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </SectionCard>
        )}
      </section>
      <section
        data-tour="org-governance"
        hidden={tab !== "governance"}
        className="flex flex-1 flex-col gap-4"
      >
        <SettingsDrafts>
          {org && <OrgCurrency org={org} />}
          {org && <OrgSpendingLimit org={org} />}
          {org && <OrgApprovalWaiver org={org} />}
          {org && <OrgAgentsPerChat org={org} />}
          {org && <OrgAttachmentReader org={org} />}
          {org && <OrgRoutineTrust org={org} />}
          {org && <OrgPublicAttribution org={org} />}
          {org && <OrgPublicLiveData org={org} />}
          {org && <OrgHousekeeping org={org} />}
        </SettingsDrafts>
      </section>
      {tab === "security" && org && canSettings && (
        <>
          <OrgMfaPolicy org={org} />
          <OrgKeyAutoRevoke org={org} />
        </>
      )}
      {tab === "security" &&
        org?.is_personal === false &&
        tenantId === id &&
        can(Perm.orgDelete) && <DeleteOrganizationAction key={org.id} org={org} />}
      {tab === "reports" && <ContentReportsSection key={id} />}
      {tab === "account-activity" && <MemberAccountActivitySection key={id} organizationId={id} />}
      <section
        hidden={tab !== "assistant"}
        aria-label={t("tabAssistant")}
        className="flex flex-1 flex-col gap-4"
      >
        {can(Perm.modelsManage) && <ModelsToReview alone={!canAssistantSettings} />}
        {canAssistantSettings && (
          <SettingsDrafts>
            <div className="space-y-4">
              <h2 className={GROUP_HEADING}>{t("assistantServices")}</h2>
              {canConfigureAssistant && <OrgAssistant orgId={id} />}
              <div data-tour="org-proactivity">
                {org && (
                  <OrgProactivity org={org} collapsible defaultOpen={tabParam === "proactivity"} />
                )}
              </div>
              {org && canSettings && (
                <OrgVoiceSettings org={org} collapsible={tabParam !== "voice"} />
              )}
            </div>
            {org && canSystemServices && (
              <section className="space-y-4" aria-label={t("backgroundServices")}>
                <h2 className={GROUP_HEADING}>{t("backgroundServices")}</h2>
                <OrgSystemAgents org={org} excludeBriefing />
              </section>
            )}
            {org && canSettings && <OrgChatHomeSettings org={org} />}
          </SettingsDrafts>
        )}
      </section>
      {tab === "members" && memberDetails && (
        <MemberDetails
          key={memberDetails.user_id}
          member={memberDetails}
          self={memberDetails.user_id === user?.id}
          canManage={canManage}
          showMfa={showMfaStatus}
          activityOrganizationId={canSeeMemberActivity ? id : undefined}
          roles={assignable}
          roleLabel={roleLabel}
          onClose={() => setSelectedId(null)}
          onRoleChange={(role) => changeRole(memberDetails.user_id, role)}
          onRemove={() => setRemoving(memberDetails)}
          onTransfer={canTransfer ? () => transferOwnership(memberDetails.user_id) : undefined}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => {
          if (!open && !removingBusy) setRemoving(null);
        }}
        title={tc("removeNamedConfirm", { name: removing?.full_name || removing?.email || "" })}
        confirmLabel={tc("removeNamed", { name: removing?.full_name || removing?.email || "" })}
        loading={removingBusy}
        destructive
        onConfirm={async () => {
          if (!removing || removingBusy) return;
          setRemovingBusy(true);
          try {
            if (await removeMember(removing.user_id)) {
              setRemoving(null);
              setSelectedId(null);
            }
          } finally {
            setRemovingBusy(false);
          }
        }}
      />
      {canManage && (
        <InviteMemberDialog open={inviteOpen} onOpenChange={setInviteOpen} orgId={id} />
      )}
      {canManage && <InviteLinkDialog open={linkOpen} onOpenChange={setLinkOpen} orgId={id} />}
    </div>
  );
}
