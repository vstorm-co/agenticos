"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useShell } from "@/hooks/use-shell";
import { useAuthStore } from "@/stores";
import Link from "next/link";
import { X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

import { ROUTES } from "@/lib/constants";
import { usePathname } from "@/lib/locale-navigation";
import { isPublicSurface } from "@/lib/public-surfaces";
import { useTranslations } from "next-intl";

const STORAGE_KEY = "cookie.consent";

interface CookieConsent {
  essential: true;
  analytics: boolean;
  functional: boolean;
  decided_at: string;
}

function readConsent(): CookieConsent | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (typeof parsed.decided_at !== "string") return null;
    return parsed as CookieConsent;
  } catch {
    return null;
  }
}

function writeConsent(consent: CookieConsent) {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(consent));
  window.dispatchEvent(new Event("cookie-consent-change"));
}

export function CookieBanner() {
  const t = useTranslations("legal");
  // Only for visitors who have not signed in. Inside the product it covered the
  // page to ask permission for something this deployment does not do - there is
  // no analytics script here, and nothing reads the stored consent. What a
  // signed-in employee's session may record is the operator's own policy, not a
  // question a browser prompt can settle.
  const { isAuthenticated } = useAuthStore();
  // Nor on a page served to somebody who is not a member. There is no optional
  // cookie there to consent to - a hosted page stores one key, the visitor's own
  // continuity key, which is what brings a bookmarked link back to its thread - so
  // the prompt's only effect was to sit over the composer and cover Send (#644).
  const surface = isPublicSurface(usePathname());
  // Native apps use essential session storage only. This visitor banner
  // covered the phone's sign-in button and the desktop's companion windows.
  const inShell = useShell() !== null;
  const [show, setShow] = useState(false);
  const [showPrefs, setShowPrefs] = useState(false);
  const [analytics, setAnalytics] = useState(true);
  const [functional, setFunctional] = useState(true);
  const banner = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const decide = () => {
      const consent = readConsent();
      setShow(!consent && !isAuthenticated && !surface && !inShell);
    };
    decide();
    window.addEventListener("storage", decide);
    window.addEventListener("cookie-consent-change", decide);
    return () => {
      window.removeEventListener("storage", decide);
      window.removeEventListener("cookie-consent-change", decide);
    };
  }, [isAuthenticated, surface, inShell]);

  useLayoutEffect(() => {
    const element = banner.current;
    if (!show || !element) return;
    const root = document.documentElement;
    const reserveSpace = () => {
      root.style.setProperty("--cookie-banner-height", `${element.offsetHeight}px`);
    };
    const observer = new ResizeObserver(reserveSpace);
    observer.observe(element);
    reserveSpace();
    return () => {
      observer.disconnect();
      root.style.removeProperty("--cookie-banner-height");
    };
  }, [show]);

  const close = () => setShow(false);

  const acceptAll = () => {
    writeConsent({
      essential: true,
      analytics: true,
      functional: true,
      decided_at: new Date().toISOString(),
    });
    close();
  };

  const rejectAll = () => {
    writeConsent({
      essential: true,
      analytics: false,
      functional: false,
      decided_at: new Date().toISOString(),
    });
    close();
  };

  const savePrefs = () => {
    writeConsent({
      essential: true,
      analytics,
      functional,
      decided_at: new Date().toISOString(),
    });
    close();
  };

  if (!show) return null;

  return (
    <div
      ref={banner}
      role="dialog"
      aria-labelledby="cookie-banner-title"
      className="fixed inset-x-0 bottom-0 z-[55] p-3 pb-[calc(0.75rem+var(--safe-bottom,0px))] max-md:max-h-[min(60dvh,var(--app-height,100dvh))] max-md:overflow-y-auto max-md:overscroll-contain md:right-4 md:bottom-4 md:left-auto md:max-w-sm md:p-0"
    >
      <div className="border-border bg-card text-foreground shadow-float rounded-2xl border">
        <div className="flex items-start gap-2 p-4 pb-3">
          <div className="min-w-0 flex-1">
            <p id="cookie-banner-title" className="text-sm font-medium">
              {t("weUseCookies")}
            </p>
            <p className="text-muted-foreground mt-0.5 text-xs leading-5">
              {t.rich("cookieBannerBody", {
                policy: (chunks) => (
                  <Link
                    href={ROUTES.LEGAL_COOKIES}
                    className="text-foreground underline-offset-4 hover:underline"
                  >
                    {chunks}
                  </Link>
                ),
              })}
            </p>
          </div>
          <Button variant="ghost" size="icon-sm" aria-label={t("close")} onClick={close}>
            <X />
          </Button>
        </div>

        {showPrefs && (
          <div className="border-border space-y-3 border-t px-4 py-3">
            <Toggle
              id="cookie-essential"
              label={t("essential")}
              description={t("requiredKeepYouSigned")}
              checked
              disabled
              onChange={() => {}}
            />
            <Toggle
              id="cookie-analytics"
              label={t("analytics")}
              description={t("aggregatedAnonymizedUsageData")}
              checked={analytics}
              onChange={setAnalytics}
            />
            <Toggle
              id="cookie-functional"
              label={t("functional")}
              description={t("remembersPreferencesThemeCookie")}
              checked={functional}
              onChange={setFunctional}
            />
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 px-4 pb-4 max-md:[&>button]:min-h-11">
          {showPrefs ? (
            <>
              <Button size="sm" onClick={savePrefs}>
                {t("savePreferences")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setShowPrefs(false)}>
                {t("back")}
              </Button>
            </>
          ) : (
            <>
              <Button size="sm" onClick={acceptAll}>
                {t("acceptAll")}
              </Button>
              <Button size="sm" variant="outline" onClick={rejectAll}>
                {t("rejectOptional")}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="text-muted-foreground ml-auto px-2"
                onClick={() => setShowPrefs(true)}
              >
                {t("preferences")}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Toggle({
  id,
  label,
  description,
  checked,
  disabled,
  onChange,
}: {
  id: string;
  label: string;
  description: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="flex items-start justify-between gap-3">
      <label htmlFor={id} className="min-w-0 flex-1">
        <span className="block text-xs font-medium">{label}</span>
        <span className="text-muted-foreground mt-0.5 block text-xs leading-snug">
          {description}
        </span>
      </label>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </div>
  );
}
