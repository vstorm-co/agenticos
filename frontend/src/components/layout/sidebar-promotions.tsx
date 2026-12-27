"use client";

import type { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import { DesktopInstallButton } from "./desktop-install-prompt";

type Promotions = ReturnType<typeof useSidebarPromotions>;

/** The desktop app, as one icon in the footer row while the server offers it. */
export function SidebarDesktopOffer({ promotions }: { promotions: Promotions }) {
  if (!promotions.data?.items.some((entry) => entry.kind === "desktop")) return null;
  return (
    <DesktopInstallButton
      dismiss={promotions.dismissDesktop}
      dismissing={promotions.dismissingDesktop}
    />
  );
}
