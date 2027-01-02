"use client";

import { MonitorDown } from "lucide-react";
import { useTranslations } from "next-intl";

import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";

const RELEASES = "https://github.com/vstorm-co/agenticos/releases/latest";

/**
 * The desktop app, one row of the account menu while the server offers it.
 * Following it rests the offer for the server's fourteen days.
 */
export function DesktopOfferMenuItem() {
  const t = useTranslations("layout.desktopInstall");
  const { data, dismissDesktop } = useSidebarPromotions();
  if (!data?.items.some((entry) => entry.kind === "desktop")) return null;
  return (
    <DropdownMenuItem asChild onSelect={dismissDesktop}>
      <a href={RELEASES} target="_blank" rel="noopener noreferrer">
        <MonitorDown className="h-4 w-4" aria-hidden />
        {t("download")}
      </a>
    </DropdownMenuItem>
  );
}
