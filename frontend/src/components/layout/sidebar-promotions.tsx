"use client";

import { OnboardingReminderCard } from "@/components/onboarding/onboarding-reminder";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import type { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import { DesktopInstallButton } from "./desktop-install-prompt";

type Promotions = ReturnType<typeof useSidebarPromotions>;

/**
 * The setup card above the sidebar's footer. One server decision says whether it
 * shows, and how far the setup has got; unresolved, it renders nothing.
 */
export function SidebarPromotions({
  promotions,
  collapsed = false,
  onNavigate,
}: {
  promotions: Promotions;
  collapsed?: boolean;
  onNavigate?: () => void;
}) {
  const { href } = useOnboardingResume();
  const item = promotions.data?.items.find((entry) => entry.kind === "onboarding");
  if (item?.kind !== "onboarding") return null;
  return (
    <OnboardingReminderCard
      reminder={{
        href,
        scope: item.scope,
        snoozeDays: item.snooze_days,
        progress:
          item.steps_total != null ? { done: item.steps_done ?? 0, total: item.steps_total } : null,
        dismiss: promotions.dismissOnboarding,
        dismissing: promotions.dismissingOnboarding,
        failed: promotions.onboardingError,
      }}
      collapsed={collapsed}
      onNavigate={onNavigate}
    />
  );
}

/** The desktop app, as one icon in the footer row while the server offers it. */
export function SidebarDesktopOffer({ promotions }: { promotions: Promotions }) {
  if (!promotions.data?.items.some((entry) => entry.kind === "desktop")) return null;
  return (
    <DesktopInstallButton
      dismiss={promotions.dismissDesktop}
      dismissing={promotions.dismissingDesktop}
    />
  );
}
