"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { Switch } from "@/components/ui";
import { PhoneSettings } from "@/components/phone/phone-settings";
import { NotificationRoutes } from "@/components/settings/notification-routes";
import { PushSettings } from "@/components/settings/push-settings";
import { NotificationEventPreferences } from "@/components/settings/notification-event-preferences";
import { ServiceCard } from "@/components/settings/service-card";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { useAuth } from "@/hooks";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { useTranslations } from "next-intl";

/**
 * Every toggle on this page controls a real send.
 *
 * The rule this page lives by: a preference is only real once something
 * consults it before sending. The first section's three switches each write
 * one `notify_*` column through PATCH `/users/me`; the second section's
 * switches PATCH `/notifications/preferences`, one `(event_type, channel)`
 * row at a time. Both are wired on both sides
 * (`backend/tests/test_notifications.py`,
 * `backend/tests/integration/test_notification_center.py`). A switch with no
 * sender behind it does not belong here; this page once had four of those,
 * saving to localStorage that nothing read.
 *
 * The transactional emails are listed without switches on purpose: each one
 * carries access to an account or an organization, so the honest control is
 * no control, with the reason stated. `security_event`/`configuration_changed`
 * are the same shape, one layer up (#1598, Decision 4) - mandatory, and so
 * never offered a toggle by `GET /notifications/preferences` either.
 */

type PreferenceKey = "notify_budget_alerts" | "notify_approval_requests" | "notify_usage_reports";

interface OptionalEmail {
  key: PreferenceKey;
  /** Catalog key: the name, plus `Trigger` and `Audience` for its two sentences. */
  words: string;
}

const OPTIONAL_EMAILS: readonly OptionalEmail[] = [
  { key: "notify_budget_alerts", words: "optionalBudget" },
  { key: "notify_approval_requests", words: "optionalApprovals" },
  { key: "notify_usage_reports", words: "optionalUsage" },
];

interface SentEmail {
  key: string;
  /** Catalog key: the name, plus `Trigger` and `Reason`. Every entry needs a reason;
   * that is the point of the section. */
  words: string;
}

const SENT_EMAILS: readonly SentEmail[] = [
  { key: "welcome", words: "sentWelcome" },
  { key: "password_reset", words: "sentPasswordReset" },
  { key: "invitation", words: "sentInvitation" },
];

export default function NotificationsSettingsPage() {
  const tErrors = useTranslations("errors");

  const t = useTranslations("pages.settings");
  const { user } = useAuth();
  const { setUser } = useAuthStore();
  const [saving, setSaving] = useState<PreferenceKey | null>(null);

  if (!user) {
    return null;
  }

  const handleToggle = async (key: PreferenceKey, enabled: boolean) => {
    if (saving !== null) return;
    setSaving(key);
    try {
      const updated = await apiClient.patch<User>("/users/me", { [key]: enabled });
      setUser(updated);
    } catch (err) {
      toast.error(
        err instanceof ApiError ? getErrorMessage(err, tErrors) : t("failedSavePreference"),
      );
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className="flex flex-1 flex-col gap-4">
      <SectionCard framed title={t("agentActivity")} description={t("emailsAboutRunsNobody")}>
        {OPTIONAL_EMAILS.map((email) => (
          <SettingsRow
            key={email.key}
            label={t(email.words)}
            htmlFor={`notify-${email.key}`}
            description={t(`${email.words}Trigger`)}
            descriptionId={`notify-${email.key}-trigger`}
            control={
              <Switch
                id={`notify-${email.key}`}
                aria-label={t(email.words)}
                aria-describedby={`notify-${email.key}-trigger`}
                checked={user[email.key] ?? true}
                disabled={saving !== null}
                onCheckedChange={(enabled) => handleToggle(email.key, enabled)}
              />
            }
          >
            <NativeDisclosure className="group/audience text-muted-foreground text-[13px]">
              <summary className="hover:text-foreground touch:min-h-10 flex min-h-6 w-fit cursor-pointer list-none items-center gap-1 py-1 [&::-webkit-details-marker]:hidden">
                <ChevronRight
                  className="h-3 w-3 transition-transform group-open/audience:rotate-90 motion-reduce:transition-none"
                  aria-hidden
                />
                {t("whoReceivesThis")}
              </summary>
              <p className="max-w-2xl pt-1 leading-5">{t(`${email.words}Audience`)}</p>
            </NativeDisclosure>
          </SettingsRow>
        ))}
      </SectionCard>

      <NotificationEventPreferences />
      <PushSettings />
      <NotificationRoutes />
      <PhoneSettings />

      <ServiceCard collapsible action={null} title={t("alwaysSent")}>
        <ul className="divide-border divide-y">
          {SENT_EMAILS.map((email) => (
            <li key={email.key} className="space-y-0.5 py-3 first:pt-0 last:pb-0">
              <p className="text-foreground text-sm font-medium [overflow-wrap:anywhere]">
                {t(email.words)}
              </p>
              <p className="text-muted-foreground text-[13px] leading-5">
                {t(`${email.words}Trigger`)}
              </p>
              <p className="text-muted-foreground text-[13px] leading-5">
                <span className="text-foreground/70 font-medium">{t("notOptional")}</span>
                {t(`${email.words}Reason`)}
              </p>
            </li>
          ))}
        </ul>
      </ServiceCard>

      <ServiceCard collapsible action={null} title={t("whatNotSent")}>
        <ul className="text-muted-foreground space-y-2 text-[13px] leading-5">
          <li>
            <span className="text-foreground/70 font-medium">{t("noMarketingEmail")}</span>
            {t("selfHostedDeploymentThere")}
          </li>
          <li>
            <span className="text-foreground/70 font-medium">{t("noBillingEmail")}</span>
            {t("nothingHereChargesYou")}
          </li>
        </ul>
      </ServiceCard>
    </div>
  );
}
