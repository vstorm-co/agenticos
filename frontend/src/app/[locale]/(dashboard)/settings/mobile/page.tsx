import { MobileSettingsPanel } from "@/components/mobile/mobile-settings";
import { MobileSetupPanel } from "@/components/mobile/mobile-setup";
import { AddPhone } from "@/components/mobile/add-phone";

/** The mobile app: pairing a phone by QR (#2097). */
export default function MobileAppPage() {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <MobileSettingsPanel />
      <MobileSetupPanel />
      <AddPhone />
    </div>
  );
}
