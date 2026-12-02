"use client";

import { useId, useRef, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { OnboardingReminderCard } from "@/components/onboarding/onboarding-reminder";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import type { SidebarPromotion } from "@/lib/sidebar-promotions-api";
import cardStyles from "@/components/onboarding/onboarding-reminder.module.css";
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
  const setup = useTranslations("start.scopes");
  const personal = useTranslations("start.sidebarReminder");
  const desktop = useTranslations("layout.desktopInstall");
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
      cards={items.map((item) => ({
        kind: item.kind,
        title:
          item.kind === "desktop"
            ? desktop("title")
            : item.scope === "personal"
              ? personal("heading")
              : setup(`${item.scope}.title`),
        content: card(item, true),
      }))}
    />
  );
}

function PromotionCarousel({
  cards,
}: {
  cards: readonly { kind: SidebarPromotion["kind"]; title: string; content: ReactNode }[];
}) {
  const t = useTranslations("layout.sidebarPromotions");
  const id = useId();
  const track = useRef<HTMLDivElement>(null);
  const [slide, setSlide] = useState(0);

  const select = (index: number) => {
    const viewport = track.current;
    const target = viewport?.children.item(index);
    if (viewport && target) {
      viewport.scrollLeft +=
        target.getBoundingClientRect().left - viewport.getBoundingClientRect().left;
      setSlide(index);
    }
  };

  return (
    <section
      aria-label={t("title")}
      aria-roledescription={t("carousel")}
      className={cardStyles.card}
    >
      <div className={styles.controls}>
        {cards.map(({ kind, title }, index) => (
          <button
            key={kind}
            type="button"
            aria-label={title}
            aria-controls={`${id}-${kind}`}
            aria-current={slide === index ? "true" : undefined}
            onClick={() => select(index)}
          />
        ))}
      </div>
      <div
        ref={track}
        className={styles.slides}
        onScroll={(event) => {
          const { clientWidth, scrollLeft } = event.currentTarget;
          if (clientWidth > 0) {
            setSlide(Math.min(cards.length - 1, Math.round(Math.abs(scrollLeft) / clientWidth)));
          }
        }}
      >
        {cards.map(({ kind, content }, index) => (
          <div
            key={kind}
            id={`${id}-${kind}`}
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
      <span className="sr-only" role="status">
        {t("position", { current: slide + 1, total: cards.length })}
      </span>
    </section>
  );
}
