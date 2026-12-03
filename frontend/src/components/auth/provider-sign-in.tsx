"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

import { AuthHeading } from "@/components/auth/auth-heading";
import { DirectoryLoginForm } from "@/components/auth/directory-login-form";
import { InvitationBanner } from "@/components/auth/invitation-banner";
import { OAuthBlock, useSignInProviders } from "@/components/auth/oauth-buttons";
import { returnToForAttempt } from "@/lib/oauth-return";
import type { StagedInvitationPreview } from "@/types";

/**
 * Sign-in on a deployment without passwords: SSO providers and the directory.
 * An invitee reaches it from sign-in and sign-up alike, and in both the provider
 * creates or finds the account, so the invitation always reads as signing in.
 */
export function ProviderSignIn({
  error,
  invitation,
}: {
  error?: string;
  invitation?: StagedInvitationPreview | null;
}) {
  const t = useTranslations("auth");
  const search = useSearchParams();
  const signInProviders = useSignInProviders();
  const [directory, setDirectory] = useState(false);
  return (
    <div className="space-y-6">
      {invitation && <InvitationBanner invitation={invitation} action="signIn" />}
      <div className="space-y-1.5">
        <AuthHeading>{t("signInHeading")}</AuthHeading>
        <p className="text-muted-foreground text-[13px] leading-5">
          {signInProviders.length ? t("providerSignInOnly") : t("providerSignInUnavailable")}
        </p>
      </div>
      {error && (
        <p role="alert" className="text-destructive-ink text-sm">
          {error}
        </p>
      )}
      {directory ? (
        <DirectoryLoginForm
          onBack={() => setDirectory(false)}
          backLabel={t("chooseSignInMethod")}
        />
      ) : (
        <OAuthBlock
          label={t("orSignInWith")}
          divider={false}
          returnTo={returnToForAttempt(search)}
          onDirectorySignIn={() => setDirectory(true)}
        />
      )}
    </div>
  );
}
