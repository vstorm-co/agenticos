"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { StepUpDialog } from "@/components/auth/step-up-dialog";
import { DesktopAccessBridge } from "@/components/desktop/desktop-access-bridge";
import { AccountNotices } from "@/components/layout/account-notices";
import { BrowserTimeZone } from "@/components/layout/browser-time-zone";
import { DocumentLanguage } from "@/components/layout/document-language";
import { CookieBanner } from "@/components/legal/cookie-banner";

/** What stands around every screen of a locale, on the web and in an app's own build. */
export function LocaleFrame({ children }: { children: ReactNode }) {
  const t = useTranslations("common");
  return (
    <>
      <DocumentLanguage />
      <BrowserTimeZone>
        <a href="#main" className="skip-link">
          {t("skipToContent")}
        </a>
        {children}
        <DesktopAccessBridge />
        <AccountNotices />
        <StepUpDialog />
        <CookieBanner />
      </BrowserTimeZone>
    </>
  );
}
