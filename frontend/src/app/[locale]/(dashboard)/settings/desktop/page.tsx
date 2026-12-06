"use client";

import { DesktopTab } from "@/components/desktop/desktop-only";
import { ReadinessPanel } from "@/components/desktop/readiness-panel";
import { DesktopNotificationSettings } from "@/components/desktop/notification-settings";
import { DeviceSettings } from "@/components/desktop/device-settings";
import { PinnedSettings } from "@/components/desktop/pinned-settings";
import { WindowSettings } from "@/components/desktop/window-settings";

/**
 * A desktop app tab: shown in the tab row only inside the app (`settings-tabs.ts`).
 * A browser that followed a link here reads one card saying where these
 * settings live rather than one per section.
 */
export default function DesktopAppPage() {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <DesktopTab>
        <ReadinessPanel />
        <DesktopNotificationSettings />
        <DeviceSettings />
        <WindowSettings />
        <PinnedSettings />
      </DesktopTab>
    </div>
  );
}
