"use client";

import { glideOrJump } from "@/lib/motion";
import { scrollWithin } from "@/lib/scroll-within";

import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";

import { PageHeader } from "@/components/dashboard/page-header";
import { PageTabs } from "@/components/dashboard/page-tabs";

import { SETTINGS_TABS } from "./settings-tabs";
import { useTranslations } from "next-intl";

export default function SettingsLayout({ children }: { children: ReactNode }) {
  const t = useTranslations("pages.settings");
  const pathname = usePathname();
  const start = useRef<HTMLDivElement>(null);
  const previousPath = useRef(pathname);
  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    if (start.current) scrollWithin(start.current, "start", glideOrJump());
  }, [pathname]);
  return (
    <div ref={start} className="flex min-h-0 flex-1 scroll-mt-16 flex-col space-y-4 lg:scroll-mt-6">
      <PageHeader title={t("settings")} help={t("help")} />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-5">
        <div data-tour="settings-tabs">
          <PageTabs tabs={SETTINGS_TABS} overflow="compact" ariaLabel={t("settings")} />
        </div>
        {/* One column of section cards, on the page title's left edge: a card
            stretched across a wide screen put its switch a hand's width from
            the words that say what it does. */}
        <div className="flex min-h-0 w-full max-w-4xl min-w-0 flex-1 flex-col">{children}</div>
      </div>
    </div>
  );
}
