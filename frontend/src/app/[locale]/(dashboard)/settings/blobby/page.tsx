"use client";

import { BlobbySettingsPanel } from "@/components/desktop/blobby-settings";

/** A desktop app tab: shown in the tab row only inside the app (`settings-tabs.ts`). */
export default function BlobbyPage() {
  return (
    <div className="space-y-6">
      <BlobbySettingsPanel />
    </div>
  );
}
