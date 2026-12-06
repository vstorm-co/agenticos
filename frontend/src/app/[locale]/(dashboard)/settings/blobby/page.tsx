"use client";

import { BlobbySettingsPanel } from "@/components/desktop/blobby-settings";

/** A desktop app tab: shown in the tab row only inside the app (`settings-tabs.ts`). */
export default function BlobbyPage() {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <BlobbySettingsPanel />
    </div>
  );
}
