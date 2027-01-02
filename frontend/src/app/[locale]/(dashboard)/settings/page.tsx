"use client";

import { useEffect } from "react";

import { PageTabIndex } from "@/components/dashboard/page-tabs";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { PHONE_QUERY, usePhoneLayout } from "@/hooks/use-phone-layout";
import { ROUTES } from "@/lib/constants";

import { SETTINGS_TABS } from "./settings-tabs";

/** A phone lists the sections here; a wide window has them beside each page and opens the first. */
export default function SettingsIndex() {
  const phone = usePhoneLayout();
  const { replace } = useConsoleRouter();
  useEffect(() => {
    if (!window.matchMedia(PHONE_QUERY).matches) replace(ROUTES.SETTINGS_PROFILE);
  }, [phone, replace]);
  return phone ? <PageTabIndex tabs={SETTINGS_TABS} /> : null;
}
