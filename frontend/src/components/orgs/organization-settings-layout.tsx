"use client";

import { createContext, useContext, useEffect, useId, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { useTranslations } from "next-intl";
import {
  Archive,
  Building2,
  CreditCard,
  Flag,
  History,
  LockKeyhole,
  Network,
  ShieldCheck,
  Sparkles,
  Users,
  UsersRound,
} from "lucide-react";

import { PageHeader } from "@/components/dashboard/page-header";
import { PageTabs, type PageTab } from "@/components/dashboard/page-tabs";
import { SetupIndicator } from "@/components/settings/setup-indicator";
import { OrganizationProfileSettings } from "@/components/teams/organization-profile-settings";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  EntityAvatar,
} from "@/components/ui";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { useAssistant } from "@/hooks/use-assistant";
import { useOrganizationList, useTenantId } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useSystemAgents } from "@/hooks/use-system-agents";
import { useUrlState } from "@/hooks/use-url-state";
import { stripLocale } from "@/lib/active-route";
import { ROUTES } from "@/lib/constants";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import {
  architectSetupHints,
  proactivitySetupHints,
  systemAgentSetupHints,
  voiceSetupHints,
} from "@/lib/setup-hints";
import { useOrgStore } from "@/stores";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { Organization } from "@/types";
import { Perm } from "@/types/permissions";

type MemberTab =
  "members" | "reports" | "governance" | "security" | "account-activity" | "assistant";

const OrganizationSettingsContext = createContext<{
  org: Organization | undefined;
  tab: MemberTab;
  tabParam: string | null;
  canConfigureAssistant: boolean;
  canSystemServices: boolean;
  /** Whether the AI & services tab holds the organization's settings, not only its models. */
  canAssistantSettings: boolean;
} | null>(null);

export function useOrganizationSettings() {
  const settings = useContext(OrganizationSettingsContext);
  // i18n-exempt: programmer error for a page rendered outside its required provider.
  if (!settings) throw new Error("Organization settings must be rendered inside their layout");
  return settings;
}

export function OrganizationSettingsLayout({ id, children }: { id: string; children: ReactNode }) {
  const t = useTranslations("pages.orgs");
  const tSetup = useTranslations("setupHints");
  const setupId = useId();
  const pathname = stripLocale(usePathname());
  const { data: orgs } = useOrganizationList();
  const org = orgs?.find((item) => item.id === id);
  const { can, isLoaded } = usePermissions();
  const router = useConsoleRouter();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const tenantId = useTenantId();
  const memberHref = ROUTES.ORG_MEMBERS(id);
  const memberPage = pathname === memberHref;
  const directoryUnavailable = tenantId === id && isLoaded && !can(Perm.membersView);
  const canManage = tenantId === id && can(Perm.membersManage);
  const canSettings = tenantId === id && can(Perm.orgSettings);
  const canSeeAllAccountActivity = tenantId === id && can(Perm.orgDelete);
  const canBudget = tenantId === id && can(Perm.budgetsManage);
  const canGovern = canBudget || (tenantId === id && can(Perm.approvalsDecide)) || canSettings;
  const { assistant } = useAssistant({ enabled: activeOrgId === id });
  // Off by default, with no agent until switched on: the switch is how it is installed.
  const canConfigureAssistant = activeOrgId === id && !!assistant?.can_configure;
  const canSystemServices = canBudget;
  const canAssistantSettings =
    canConfigureAssistant || canSystemServices || canSettings || tenantId !== id;
  // Model profiles are managed with models:manage alone, and their review sits here.
  const canShowServices = canAssistantSettings || (tenantId === id && can(Perm.modelsManage));
  const { roles: systemRoles, error: systemRolesError } = useSystemAgents(canSystemServices);
  const [tabParam, setTabParam] = useUrlState("tab");

  const routes = {
    reports: `${memberHref}?tab=reports`,
    governance: `${memberHref}?tab=governance`,
    security: `${memberHref}?tab=security`,
    "account-activity": `${memberHref}?tab=account-activity`,
    assistant: `${memberHref}?tab=assistant`,
  };
  const requestedTab = tabParam === "voice" || tabParam === "proactivity" ? "assistant" : tabParam;
  const tab: MemberTab =
    (requestedTab === "reports" && canManage) ||
    (requestedTab === "governance" && canGovern) ||
    (requestedTab === "security" && canSettings) ||
    (requestedTab === "account-activity" && canSeeAllAccountActivity) ||
    (requestedTab === "assistant" && canShowServices)
      ? requestedTab
      : "members";
  // Only tabs decided by permissions alone: AI & services also waits on the assistant read.
  const refused =
    memberPage &&
    isLoaded &&
    tenantId === id &&
    tab === "members" &&
    (["reports", "governance", "security", "account-activity"] as const).some(
      (name) => name === requestedTab,
    );
  const [unavailable, setUnavailable] = useState(false);
  if (refused && !unavailable) setUnavailable(true);
  useEffect(() => {
    if (refused) setTabParam(null);
  }, [refused, setTabParam]);

  const hints = [
    ...(org && canSettings ? voiceSetupHints(org) : []),
    ...(org && canBudget ? proactivitySetupHints(org) : []),
    ...(canConfigureAssistant && assistant ? architectSetupHints(assistant) : []),
    ...(canSystemServices && !systemRolesError
      ? (systemRoles ?? []).flatMap(systemAgentSetupHints)
      : []),
  ];
  // What an owner sets up first leads - members, then the assistant and its
  // services. Roles closes the row with the catalog and custom role controls.
  const tabs: PageTab[] = [];
  if (!directoryUnavailable)
    tabs.push({ href: memberHref, labelKey: "members", icon: Users, tour: "org-tab-members" });
  if (canShowServices)
    tabs.push({
      href: routes.assistant,
      labelKey: "aiAndServices",
      icon: Sparkles,
      tour: "org-tab-assistant",
      descriptionId: hints.length ? setupId : undefined,
      indicator: <SetupIndicator hints={hints} className="-me-1.5" focusable={false} />,
    });
  if (!directoryUnavailable)
    tabs.push({
      href: ROUTES.ORG_GROUPS(id),
      labelKey: "groups",
      icon: UsersRound,
      tour: "org-tab-groups",
    });
  if (canManage)
    tabs.push({
      href: ROUTES.ORG_DIRECTORY(id),
      labelKey: "directory",
      icon: Network,
      tour: "org-tab-directory",
    });
  if (canGovern)
    tabs.push({
      href: routes.governance,
      labelKey: "budgetAndApprovals",
      icon: CreditCard,
      tour: "org-tab-governance",
    });
  if (canSettings)
    tabs.push({
      href: routes.security,
      labelKey: "security",
      icon: LockKeyhole,
      tour: "org-tab-security",
    });
  if (canSettings)
    tabs.push({
      href: ROUTES.ORG_RETENTION(id),
      labelKey: "dataRetention",
      icon: Archive,
      tour: "org-tab-retention",
    });
  if (canManage)
    tabs.push({ href: routes.reports, labelKey: "reports", icon: Flag, tour: "org-tab-reports" });
  if (canSeeAllAccountActivity)
    tabs.push({ href: routes["account-activity"], labelKey: "accountActivity", icon: History });
  tabs.push({
    href: ROUTES.ORG_ROLES(id),
    labelKey: "roles",
    icon: ShieldCheck,
    tour: "org-tab-roles",
  });

  const workspaceOpen = memberPage && tabParam === "profile";
  const needsRoles =
    directoryUnavailable &&
    !workspaceOpen &&
    ((memberPage && tab === "members") || pathname === ROUTES.ORG_GROUPS(id));
  useEffect(() => {
    if (needsRoles) router.replace(ROUTES.ORG_ROLES(id));
  }, [needsRoles, router, id]);
  const closeWorkspace = () =>
    useUnsavedChangesStore.getState().leave(() => setTabParam(null), [`org-profile:${id}`]);
  // Query-backed views share the same route so form and table filters can stay mounted.
  const switchTab = (next: string | null) => {
    if (window.location.hash && next !== tabParam) {
      const current = new URL(window.location.href);
      current.hash = "";
      window.history.replaceState(window.history.state, "", current);
    }
    setUnavailable(false);
    setTabParam(next);
  };

  return (
    <OrganizationSettingsContext
      value={{ org, tab, tabParam, canConfigureAssistant, canSystemServices, canAssistantSettings }}
    >
      <div data-settings-layout className="flex min-h-0 min-w-0 flex-1 flex-col gap-3 md:gap-4">
        <PageHeader
          title={org?.name ?? t("organizations")}
          icon={
            org && (
              <EntityAvatar
                seed={org.id}
                name={org.name}
                imageSrc={`/api/orgs/${id}/avatar?v=${org.updated_at ?? ""}`}
                hasImage={!!org.avatar_url}
                colorSlot={org.avatar_color}
                className="size-9 max-md:size-10"
                ariaHidden
              />
            )
          }
          breadcrumbs={[
            { label: t("organizations"), href: ROUTES.ORGS },
            { label: org?.name ?? t("members") },
          ]}
          secondaryActions={
            memberPage ? (
              <Button
                variant="outline"
                data-tour="org-tab-profile"
                onClick={() => setTabParam("profile")}
              >
                <Building2 aria-hidden />
                {t("editWorkspace")}
              </Button>
            ) : (
              org && (
                <Button asChild variant="outline">
                  <Link href={`${memberHref}?tab=profile`}>
                    <Building2 aria-hidden />
                    {t("editWorkspace")}
                  </Link>
                </Button>
              )
            )
          }
        />
        <div data-tour="org-tabs" className="min-w-0 shrink-0">
          <PageTabs
            tabs={tabs.map((entry) =>
              memberPage && (entry.href === memberHref || entry.href.startsWith(`${memberHref}?`))
                ? {
                    ...entry,
                    onActivate: () =>
                      switchTab(new URLSearchParams(entry.href.split("?")[1]).get("tab")),
                  }
                : entry,
            )}
            activeHref={memberPage && tab !== "members" ? routes[tab] : pathname}
            overflow="scroll"
            ariaLabel={t("organizations")}
          />
          {hints.length > 0 && (
            <span id={setupId} className="sr-only">
              {hints.map((hint) => tSetup(hint)).join(" ")}
            </span>
          )}
        </div>
        {unavailable && (
          <p role="status" className="text-muted-foreground text-sm">
            {t("tabUnavailable")}
          </p>
        )}
        <div className="flex min-h-0 w-full min-w-0 flex-1 flex-col">{!needsRoles && children}</div>
      </div>
      <Dialog
        open={workspaceOpen}
        onOpenChange={(open) => {
          if (!open) closeWorkspace();
        }}
      >
        <DialogContent className={`${DIALOG_FORM} ${DIALOG_SCROLL}`}>
          <DialogHeader>
            <DialogTitle>{t("editWorkspace")}</DialogTitle>
            <DialogDescription>{t("workspaceAppearanceHint")}</DialogDescription>
          </DialogHeader>
          {org && <OrganizationProfileSettings org={org} inDialog />}
        </DialogContent>
      </Dialog>
    </OrganizationSettingsContext>
  );
}
