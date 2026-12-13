"use client";

import { useLocale, useTranslations } from "next-intl";
import { cn, formatDate, formatDateTime } from "@/lib/utils";
import type { OnboardingProgressStatus } from "@/types/onboarding-status";

const ADMIN_STEPS = [
  "workspace",
  "identity",
  "profile",
  "context",
  "subscriptions",
  "team",
  "deployment",
  "organization",
  "task",
] as const;
const MEMBER_STEPS = ["welcome", "profile", "context", "subscriptions", "task"] as const;

/** The stored step stays a protocol identifier; tables show the console's own step labels. */
function useStepLabel(step: string | null | undefined): string | null {
  const admin = useTranslations("start.administration");
  const member = useTranslations("start.guided");
  const preferences = useTranslations("start.preferences");
  const experience = useTranslations("start.experience");
  const t = useTranslations("onboardingStatus");
  if (!step) return null;
  if (step === "preferences.language") return preferences("languageTitle");
  if (step === "preferences.appearance") return preferences("appearanceTitle");
  if (step === "admin.models" || step === "member.models") return experience("modelsTitle");
  if (step === "admin.tools" || step === "member.tools") return experience("toolsTitle");
  const adminStep = ADMIN_STEPS.find((key) => step === `admin.${key}`);
  if (adminStep) return admin(adminStep);
  const memberStep = MEMBER_STEPS.find((key) => step === `member.${key}`);
  return memberStep ? member(`memberStep.${memberStep}`) : t("otherStep");
}

export function OnboardingStatusCell({
  completed_at,
  current_step,
  updated_at,
}: OnboardingProgressStatus) {
  const t = useTranslations("onboardingStatus");
  const locale = useLocale();
  const step = useStepLabel(current_step);
  const status = completed_at
    ? "completed"
    : current_step || updated_at
      ? "inProgress"
      : completed_at === undefined && current_step === undefined && updated_at === undefined
        ? "unknown"
        : "notStarted";
  const timestamp = completed_at || updated_at;
  return (
    <div
      className="flex min-w-0 flex-col items-start gap-0.5"
      title={timestamp ? formatDateTime(timestamp, locale) : undefined}
    >
      {/* Plain text with a dot: a pill on every row made "Not started" as loud
          as "Completed", and a column of pills read as a wall of buttons. */}
      <span
        className={cn(
          "inline-flex items-center gap-1.5 text-sm",
          status === "completed" ? "text-foreground" : "text-muted-foreground",
        )}
      >
        <span
          aria-hidden
          className={cn(
            "size-1.5 shrink-0 rounded-full",
            status === "completed"
              ? "bg-success"
              : status === "inProgress"
                ? "bg-warning"
                : "bg-muted-foreground/40",
          )}
        />
        {t(status)}
      </span>
      {completed_at ? (
        <time dateTime={completed_at} className="text-muted-foreground text-xs">
          {formatDate(completed_at, locale)}
        </time>
      ) : step ? (
        <span className="text-muted-foreground text-xs">{step}</span>
      ) : null}
    </div>
  );
}
