"use client";

import type { ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useLocalClock } from "@/hooks/use-local-clock";
import { useAuthStore } from "@/stores";
import { PageHeader } from "./page-header";

/** What a greeting calls a person: the first word of their name, else their address's local part. */
export function firstName(
  fullName: string | null | undefined,
  email: string | undefined,
): string | null {
  const given = fullName?.trim().split(/\s+/)[0];
  if (given) return given;
  return email?.split("@")[0] || null;
}

/** Which greeting the hour asks for. */
export function partOfDay(hour: number): "night" | "morning" | "afternoon" | "evening" {
  if (hour < 6) return "night";
  if (hour < 12) return "morning";
  return hour < 18 ? "afternoon" : "evening";
}

/** The day, and under it who this page is about: a greeting, or whatever is given as the title. */
export function DashboardHeader({
  title,
  name,
  actions,
}: {
  title?: ReactNode;
  /** The title in words, when it is more than words. */
  name?: string;
  actions?: ReactNode;
}) {
  const t = useTranslations("dashboard.greeting");
  const locale = useLocale();
  const user = useAuthStore((state) => state.user);
  const now = useLocalClock();
  const greeting = now === null ? "night" : partOfDay(now.getHours());
  const person = firstName(user?.full_name, user?.email);
  const salutation = person === null ? t(greeting) : t(`${greeting}Named`, { name: person });

  return (
    <PageHeader
      // The actions share the title's line on a wide screen and take their own on a
      // narrower one, whatever the view holds: its tabs must not move.
      className="mb-7 max-md:mb-5 md:max-xl:[&_.page-actions]:w-full xl:[&_.page-actions]:shrink-0 xl:[&_[data-page-heading]]:flex-nowrap [&_[data-page-name]]:items-end"
      compactTitle={name ?? salutation}
      title={
        <span className="flex min-w-0 flex-col">
          {/* Takes no width, so what follows the title stands by the title. */}
          <span className="text-muted-foreground min-h-5 w-0 text-sm font-normal tracking-normal whitespace-nowrap">
            {now &&
              new Intl.DateTimeFormat(locale, {
                weekday: "long",
                day: "numeric",
                month: "long",
              }).format(now)}
          </span>
          <span data-soft-title className="min-w-0 truncate">
            {title ?? salutation}
          </span>
        </span>
      }
      actions={actions}
    />
  );
}
