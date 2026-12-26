"use client";
import { useTranslations } from "next-intl";
import { ProfileIdentitySettings } from "@/components/settings/profile-identity-settings";
import { ChatHomePreferences } from "@/components/settings/chat-home-preferences";
import { AppearanceSettings } from "@/components/settings/appearance-settings";
import { ChatReadingSettings } from "@/components/settings/chat-reading-settings";
import { CodingAccounts } from "@/components/settings/coding-accounts";
import { PersonalModelKeys } from "@/components/settings/personal-model-keys";
import { ChatAccounts } from "@/components/settings/chat-accounts";
import { SettingsDrafts } from "@/components/settings/settings-drafts";
import { SettingsFold } from "@/components/settings/settings-section";
import { useAuth } from "@/hooks";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useMcpOAuthOutcome } from "@/hooks/use-mcp-oauth-outcome";
import { countPersonalChanges } from "@/lib/console-experience-api";

/**
 * Who you are and how the console looks first; the preferences that mostly follow the
 * organization (navigation, galleries, chat home, prompts, reminders) fold into one row
 * that says how many of them you changed.
 */
export default function ProfileSettingsPage() {
  const { user } = useAuth();
  const t = useTranslations("settingsFold");
  const experience = useConsoleExperience();
  // An OAuth flow started before accounts moved can still return to Profile.
  useMcpOAuthOutcome();
  if (!user) return null;
  const changes = experience.data ? countPersonalChanges(experience.data) : null;
  return (
    // A container, so the cards lay out by the width the page has, not the window's.
    <div className="@container flex min-w-0 flex-1 flex-col gap-4">
      <SettingsDrafts>
        <ProfileIdentitySettings unifiedSave />
        <AppearanceSettings />
        <ChatReadingSettings />
        <SettingsFold
          tour="personal-console-expand"
          title={t("consoleTitle")}
          summary={
            changes === null
              ? t("consoleSummary")
              : changes === 0
                ? t("consoleInherited")
                : t("consoleChanged", { count: changes })
          }
        >
          <ChatHomePreferences />
        </SettingsFold>
        <div className="grid min-w-0 gap-4 @4xl:grid-cols-2">
          <ChatAccounts />
          <CodingAccounts />
        </div>
        <PersonalModelKeys />
      </SettingsDrafts>
    </div>
  );
}
