"use client";

import { useTranslations } from "next-intl";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui";
import { SETTINGS_ROW_GRID, SectionCard } from "./settings-section";
import { OnboardingReminderControls } from "./onboarding-reminder-controls";
import { ConsoleCatalogControls } from "./console-catalog-controls";
import { ConsoleNavigationDialog } from "./console-navigation-dialog";
import { ConsoleNoticeControls } from "./console-notice-controls";
import { PersonalChatCostControl } from "./chat-cost-controls";
import { ChatHomeControls } from "./chat-home-controls";
import { CHAT_HOME_ITEMS, DEFAULT_CHAT_HOME } from "@/lib/console-experience-api";
import { OnboardingResumeLink } from "@/components/onboarding/onboarding-resume-link";

export function ChatHomePreferences() {
  const t = useTranslations("consoleExperience");
  const tc = useTranslations("common");
  const experience = useConsoleExperience();
  const defaults = { ...DEFAULT_CHAT_HOME };
  for (const field of CHAT_HOME_ITEMS)
    defaults[field] = experience.data?.organization_defaults[field] ?? true;
  return (
    <>
      {experience.data?.presentation && (
        <SectionCard
          framed
          title={t("presentation.personalTitle")}
          description={t("presentation.personalHint")}
          action={
            <ConsoleNavigationDialog key={`${experience.organizationId}-${experience.userId}`} />
          }
        />
      )}
      {experience.data?.presentation && (
        <SectionCard
          framed
          title={t("catalogs.personalTitle")}
          description={t("catalogs.personalHint")}
          tour="personal-console-catalogs"
        >
          <div className={SETTINGS_ROW_GRID}>
            <ConsoleCatalogControls
              key={`${experience.organizationId}-${experience.userId}-mcp`}
              kind="mcp_gallery"
              value={experience.data.presentation.preferences.mcp_gallery}
              disabled={experience.save.isPending}
              onSave={(mcp_gallery, onSaved) =>
                experience.save.mutate({ console: { mcp_gallery } }, onSaved)
              }
            />
            <ConsoleCatalogControls
              key={`${experience.organizationId}-${experience.userId}-skills`}
              kind="skill_gallery"
              value={experience.data.presentation.preferences.skill_gallery}
              disabled={experience.save.isPending}
              onSave={(skill_gallery, onSaved) =>
                experience.save.mutate({ console: { skill_gallery } }, onSaved)
              }
            />
          </div>
        </SectionCard>
      )}
      {experience.data?.presentation && (
        <SectionCard
          framed
          title={t("presentation.noticesTitle")}
          description={t("presentation.personalNoticesHint")}
          tour="personal-console-notices"
        >
          <ConsoleNoticeControls
            className={SETTINGS_ROW_GRID}
            mode="preference"
            value={experience.data.presentation.preferences}
            ceiling={{
              desktop_install_prompt:
                experience.data.presentation.notices_available.desktop_install_prompt !== false &&
                experience.data.presentation.organization_notices.desktop_install_prompt !== false,
              product_notices:
                experience.data.presentation.notices_available.product_notices !== false &&
                experience.data.presentation.organization_notices.product_notices !== false,
            }}
            disabled={experience.save.isPending}
            onChange={(console) => experience.save.mutate({ console })}
          />
        </SectionCard>
      )}
      <SectionCard
        framed
        title={t("title")}
        description={t("personalHint")}
        action={
          experience.data && (
            <Button
              variant="ghost"
              size="sm"
              disabled={
                experience.save.isPending ||
                Object.values(experience.data.preferences).every((value) => value === null)
              }
              onClick={() => experience.save.mutate({ preferences: null })}
            >
              {t("reset")}
            </Button>
          )
        }
      >
        {experience.isPending ? (
          <LoadingState variant="skeleton-list" rows={4} />
        ) : experience.error || !experience.data ? (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void experience.refetch() }} />
        ) : (
          <ChatHomeControls
            className={SETTINGS_ROW_GRID}
            mode="inheritance"
            value={experience.data.preferences}
            defaults={defaults}
            availability={experience.data.availability}
            disabled={experience.save.isPending}
            onChange={(field, value) => experience.save.mutate({ preferences: { [field]: value } })}
          >
            {experience.data.costs && (
              <PersonalChatCostControl
                policy={experience.data.costs}
                disabled={experience.save.isPending}
                onChange={(chat_costs) => experience.save.mutate({ chat_costs })}
              />
            )}
          </ChatHomeControls>
        )}
      </SectionCard>
      <SectionCard framed title={t("remindersTitle")} description={t("remindersPersonalHint")}>
        {experience.data && (
          <OnboardingReminderControls
            className={SETTINGS_ROW_GRID}
            value={experience.data.reminders.preferences}
            available={experience.data.reminders.availability}
            defaults={{
              enabled: experience.data.reminders.organization_defaults.enabled ?? true,
              snooze_days: experience.data.reminders.organization_defaults.snooze_days ?? 1,
            }}
            disabled={experience.save.isPending}
            onChange={(reminders) => experience.save.mutate({ reminders })}
          />
        )}
        {experience.error && (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void experience.refetch() }} />
        )}
        {/* The way back to setup sits with the reminders that otherwise lead there. */}
        <OnboardingResumeLink />
      </SectionCard>
    </>
  );
}
