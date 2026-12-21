"use client";

import { useEffect } from "react";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { ROUTES } from "@/lib/constants";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";

/** Drawer links only mount after opening. Warm their routes once chat is idle. */
export function PhoneRoutePrefetch() {
  const router = useConsoleRouter();
  const { href } = useOnboardingResume();
  useEffect(() => {
    const warm = () => {
      router.prefetch(ROUTES.INBOX);
      router.prefetch(href);
    };
    if (window.requestIdleCallback) {
      const idle = window.requestIdleCallback(warm, { timeout: 2500 });
      return () => window.cancelIdleCallback(idle);
    }
    const timer = window.setTimeout(warm, 1200);
    return () => window.clearTimeout(timer);
  }, [router, href]);
  return null;
}
