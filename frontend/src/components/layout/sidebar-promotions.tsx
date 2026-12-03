"use client";

import { Fragment, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { OnboardingReminderCard } from "@/components/onboarding/onboarding-reminder";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import type { SidebarPromotion } from "@/lib/sidebar-promotions-api";
import cardStyles from "@/components/onboarding/onboarding-reminder.module.css";
import { DesktopInstallCard } from "./desktop-install-prompt";
import { cn } from "@/lib/utils";

/** One server decision supplies the cards and their order; unresolved optional data renders nothing. */
export function SidebarPromotions({
  collapsed = false,
  onNavigate,
}: {
  collapsed?: boolean;
  onNavigate?: () => void;
}) {
  const promotions = useSidebarPromotions();
  const { href } = useOnboardingResume();
  const t = useTranslations("layout.sidebarPromotions");
  if (!promotions.data) return null;
  const items = collapsed
    ? promotions.data.items.filter((item) => item.kind === "onboarding")
    : promotions.data.items;
  const card = (item: SidebarPromotion, embedded: boolean): ReactNode =>
    item.kind === "onboarding" ? (
      <OnboardingReminderCard
        reminder={{
          href,
          scope: item.scope,
          snoozeDays: item.snooze_days,
          dismiss: promotions.dismissOnboarding,
          dismissing: promotions.dismissingOnboarding,
          failed: promotions.onboardingError,
        }}
        collapsed={collapsed}
        onNavigate={onNavigate}
        embedded={embedded}
      />
    ) : (
      <DesktopInstallCard
        dismiss={promotions.dismissDesktop}
        dismissing={promotions.dismissingDesktop}
        embedded={embedded}
      />
    );
  if (items.length < 2) return items[0] ? card(items[0], false) : null;
  // Stacked rows in one card rather than a carousel: two rows are shorter than
  // one illustrated slide, and nothing is hidden behind a dot.
  return (
    <section aria-label={t("title")} className={cn(cardStyles.card, cardStyles.group)}>
      {items.map((item) => (
        <Fragment key={item.kind}>{card(item, true)}</Fragment>
      ))}
    </section>
  );
}
