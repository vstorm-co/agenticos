"use client";

import Link from "next/link";
import { useId } from "react";
import { ArrowUpRight, LogOut, ShieldCheck } from "lucide-react";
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
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { TotpSettings } from "@/components/settings/totp-settings";
import { Button } from "@/components/ui";

export function MfaSetupGate({ userId, organization }: { userId: string; organization?: string }) {
  const t = useTranslations("auth.mfa");
  const titleId = useId();
  const { appName } = useBranding();
  const { logout } = useAuth();
  const reauthenticate = useReauthenticate();
  const queryClient = useQueryClient();

  function finishSetup() {
    void reauthenticate().then(() => queryClient.invalidateQueries());
  }

  return (
    <section
      aria-labelledby={titleId}
      className="mx-auto grid min-h-[calc(100dvh-4rem)] w-full max-w-xl content-center px-4 py-8 sm:px-6"
    >
      <div className="bg-card overflow-hidden rounded-3xl border shadow-sm">
        <header className="from-brand/10 to-card relative isolate overflow-hidden border-b bg-linear-to-br p-6 sm:p-8">
          <div
            aria-hidden
            className="border-brand/10 pointer-events-none absolute -end-28 -top-24 -z-10 grid size-80 place-items-center rounded-full border"
          >
            <div className="border-brand/10 grid size-60 place-items-center rounded-full border">
              <div className="border-brand/10 size-40 rounded-full border" />
            </div>
          </div>
          <div className="mb-6 flex items-center gap-2 text-sm font-semibold">
            <BrandMark size={23} />
            <span>{appName}</span>
          </div>
          <div className="bg-card text-brand grid size-11 place-items-center rounded-2xl border shadow-sm">
            <ShieldCheck className="size-6" aria-hidden />
          </div>
          <h1 id={titleId} className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">
            {t("accessTitle")}
          </h1>
          <p className="text-muted-foreground mt-2 max-w-md text-sm leading-relaxed" role="status">
            {organization ? t("organizationBlocked", { organization }) : t("deploymentBlocked")}
          </p>
        </header>
        <div className="p-6 sm:px-8">
          <TotpSettings key={userId} userId={userId} required onDone={finishSetup} />
        </div>
        <footer className="bg-muted/35 flex flex-wrap items-center gap-x-2 gap-y-1 border-t px-4 py-2.5 sm:px-6">
          <Button type="button" variant="ghost" onClick={() => void logout()}>
            <LogOut className="size-4" aria-hidden />
            {t("signOutForMfa")}
          </Button>
          {organization && (
            <Button variant="ghost" asChild>
              <Link href={ROUTES.ORGS}>
                {t("otherOrganizations")}
                <ArrowUpRight className="size-3.5 rtl:-scale-x-100" aria-hidden />
              </Link>
            </Button>
          )}
        </footer>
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
