"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth, useReauthenticate } from "@/hooks/use-auth";
import { useOrganizationList } from "@/hooks/use-organizations";
import { organizationInPath } from "@/hooks/use-active-organization";
import { usePermissions } from "@/hooks/use-permissions";
import { ApiError } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useAuthStore, useOrgStore } from "@/stores";
import { TotpSettings } from "@/components/settings/totp-settings";
import { Button } from "@/components/ui";

export function MfaSetupGate({ userId, organization }: { userId: string; organization?: string }) {
  const t = useTranslations("auth.mfa");
  const { logout } = useAuth();
  const reauthenticate = useReauthenticate();
  const queryClient = useQueryClient();

  function finishSetup() {
    void reauthenticate().then(() => queryClient.invalidateQueries());
  }

  return (
    <section className="mx-auto grid min-h-[70vh] w-full max-w-lg content-center gap-5 px-6 py-10">
      <div className="space-y-2">
        <h1 className="text-xl font-semibold">{t("accessTitle")}</h1>
        <p className="text-muted-foreground text-sm" role="status">
          {organization ? t("organizationBlocked", { organization }) : t("deploymentBlocked")}
        </p>
      </div>
      <TotpSettings key={userId} userId={userId} required onDone={finishSetup} />
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" onClick={() => void logout()}>
          {t("signOutForMfa")}
        </Button>
        {organization && (
          <Link className="text-sm underline-offset-4 hover:underline" href={ROUTES.ORGS}>
            {t("otherOrganizations")}
          </Link>
        )}
      </div>
    </section>
  );
}

export function OrganizationMfaGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const t = useTranslations("auth.mfa");
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const user = useAuthStore((state) => state.user);
  const { data } = useOrganizationList();
  const { error } = usePermissions();

  const target = organizationInPath(pathname) ?? activeOrgId;
  const org = data?.find((candidate) => candidate.id === target);
  const failure = error instanceof ApiError && error.code === "MFA_REQUIRED" ? error.details : null;
  const globalRefusal = failure?.scope === "deployment";

  if (user && !user.mfa_verified && globalRefusal) return <MfaSetupGate userId={user.id} />;

  const accountRoute =
    pathname.endsWith(ROUTES.SETTINGS_PROFILE) ||
    pathname.endsWith(ROUTES.ORGS) ||
    /\/admin(?:\/|$)/.test(pathname);

  if (
    user &&
    !user.mfa_verified &&
    !accountRoute &&
    (org?.require_mfa || (failure?.scope === "organization" && failure.org_id === target))
  ) {
    return <MfaSetupGate userId={user.id} organization={org?.name ?? t("workspace")} />;
  }
  return children;
}
