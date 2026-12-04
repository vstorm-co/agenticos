"use client";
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
    <div className="@container/profile grid min-w-0 flex-1 content-start gap-4">
      <ProfileIdentitySettings unifiedSave />
      <div className="bg-card min-w-0 rounded-xl border px-4 pb-2">
        <AppearanceSettings />
        <ChatHomePreferences />
        <OnboardingResumeLink />
      </div>
      <div className="bg-card min-w-0 self-start rounded-xl border px-4 pb-2">
        <PersonalIntegrationAccounts />
        <ChatAccounts />
        <CodingAccounts />
      </div>
      <PersonalModelKeys />
      <div>
        <ForgetMe userId={user.id} />
      </div>
    </div>
  );
}
