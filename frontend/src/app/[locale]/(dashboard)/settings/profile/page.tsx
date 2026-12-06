"use client";
import { ProfileIdentitySettings } from "@/components/settings/profile-identity-settings";
import { ChatHomePreferences } from "@/components/settings/chat-home-preferences";
import { AppearanceSettings } from "@/components/settings/appearance-settings";
import { CodingAccounts } from "@/components/settings/coding-accounts";
import { PersonalModelKeys } from "@/components/settings/personal-model-keys";
import { ChatAccounts } from "@/components/settings/chat-accounts";
import { SettingsDrafts } from "@/components/settings/settings-drafts";
import { ForgetMe } from "@/components/memory/forget-me";
import { useAuth } from "@/hooks";
import { useMcpOAuthOutcome } from "@/hooks/use-mcp-oauth-outcome";
export default function ProfileSettingsPage() {
  const { user } = useAuth();
  // An OAuth flow started before accounts moved can still return to Profile.
  useMcpOAuthOutcome();
  if (!user) return null;
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <SettingsDrafts>
        <ProfileIdentitySettings unifiedSave />
        <AppearanceSettings />
        <ChatHomePreferences />
        <ChatAccounts />
        <CodingAccounts />
        <PersonalModelKeys />
        <ForgetMe userId={user.id} />
      </SettingsDrafts>
    </div>
  );
}
