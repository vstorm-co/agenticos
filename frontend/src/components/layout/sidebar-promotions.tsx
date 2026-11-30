"use client";

import { useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";
import { OnboardingReminderCard } from "@/components/onboarding/onboarding-reminder";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import type { SidebarPromotion } from "@/lib/sidebar-promotions-api";
import { DesktopInstallCard } from "./desktop-install-prompt";
import styles from "./sidebar-promotions.module.css";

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
  return (
    <PromotionCarousel
      key={items.map((item) => item.kind).join(":")}
      cards={items.map((item) => ({ kind: item.kind, content: card(item, true) }))}
    />
  );
}

function PromotionCarousel({ cards }: { cards: readonly { kind: string; content: ReactNode }[] }) {
  const t = useTranslations("layout.sidebarPromotions");
  const [slide, setSlide] = useState(0);
  return (
    <section aria-label={t("title")} aria-roledescription={t("carousel")} className={styles.card}>
      <div className={styles.slides} aria-live="polite" aria-atomic="true">
        {cards.map(({ kind, content }, index) => (
          <div
            key={kind}
            className={styles.slide}
            aria-hidden={slide !== index}
            inert={slide !== index}
            role="group"
            aria-roledescription={t("slide")}
            aria-label={t("position", { current: index + 1, total: cards.length })}
          >
            {content}
          </div>
        ))}
      </div>
      <div className={styles.controls}>
        <button
          type="button"
          aria-label={t("previous")}
          onClick={() => setSlide((value) => (value + cards.length - 1) % cards.length)}
        >
          <ChevronLeft className="size-3.5" aria-hidden />
        </button>
        <span aria-hidden>{t("position", { current: slide + 1, total: cards.length })}</span>
        <button
          type="button"
          aria-label={t("next")}
          onClick={() => setSlide((value) => (value + 1) % cards.length)}
        >
          <ChevronRight className="size-3.5" aria-hidden />
        </button>
      </div>
    </section>
  );
}
