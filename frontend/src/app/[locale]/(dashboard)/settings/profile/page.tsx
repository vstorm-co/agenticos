"use client";
import { TotpSettings } from "@/components/settings/totp-settings";
import { ProfileIdentitySettings } from "@/components/settings/profile-identity-settings";
import { ChatHomePreferences } from "@/components/settings/chat-home-preferences";
import { OnboardingResumeLink } from "@/components/onboarding/onboarding-resume-link";
import { AppearanceSettings } from "@/components/settings/appearance-settings";
import { PersonalIntegrationAccounts } from "@/components/settings/personal-integration-accounts";
import { CodingAccounts } from "@/components/settings/coding-accounts";
import { PersonalModelKeys } from "@/components/settings/personal-model-keys";
import { ChatAccounts } from "@/components/settings/chat-accounts";
import { ForgetMe } from "@/components/memory/forget-me";
import { useAuth } from "@/hooks";
export default function ProfileSettingsPage() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <div className="grid min-w-0 flex-1 content-start gap-5">
      <div className="bg-card rounded-2xl border px-5 pb-2 sm:px-6">
        <ProfileIdentitySettings unifiedSave />
      </div>
      {!user.impersonation && <TotpSettings key={user.id} userId={user.id} />}
      <div className="bg-card min-w-0 self-start rounded-2xl border px-5 pb-2 sm:px-6">
        <PersonalIntegrationAccounts />
        <ChatAccounts />
        <CodingAccounts />
      </div>
      <div className="bg-card min-w-0 rounded-2xl border px-5 pb-2 sm:px-6">
        <AppearanceSettings />
        <ChatHomePreferences />
        <OnboardingResumeLink />
      </div>
      <PersonalModelKeys />
      <div>
        <ForgetMe userId={user.id} />
      </div>
    </div>
  );
}
