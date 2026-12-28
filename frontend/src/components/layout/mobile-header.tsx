"use client";

import { Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePathname } from "next/navigation";

import { ROUND_CHROME } from "@/components/ui/control-styles";
import { useAssistant } from "@/hooks/use-assistant";
import { useScrolledTitle } from "@/hooks/use-scrolled-title";
import { pageOf } from "@/lib/assistant-bubbles";
import { cn } from "@/lib/utils";
import { useSidebarStore } from "@/stores";

export function MobileHeader() {
  const { toggle } = useSidebarStore();
  const pathname = usePathname();
  const page = pageOf(pathname);
  const onChat = page.startsWith("/chat") || page === "/room";
  const title = useScrolledTitle(pathname, !onChat);
  const t = useTranslations("nav");
  const { assistant } = useAssistant();
  const hasArchitect =
    assistant?.can_use &&
    assistant.agent_id !== null &&
    (assistant.status === "ready" || assistant.status === "needs_model");

  // The chat draws its own top on a phone: buttons floating over the
  // transcript, which gets the whole height (`PhoneChatBar`).
  if (onChat) return null;

  return (
    <header
      className={cn(
        "bg-background sticky top-0 z-40 flex h-12 w-full shrink-0 items-center gap-2 border-b border-transparent px-3 transition-colors duration-[var(--duration-fast)] md:hidden",
        // The bar's edge shows once the page runs under it, as a phone's own bars do.
        title !== null && "border-border",
      )}
    >
      <div id="mobile-back-slot" className="min-w-0 empty:hidden" />
      <button type="button" className={cn(ROUND_CHROME, "size-10 shrink-0")} onClick={toggle}>
        <Menu aria-hidden />
        <span className="sr-only">{t("toggleMenu")}</span>
      </button>
      <p
        aria-hidden
        data-scrolled-title
        className={cn(
          "pointer-events-none absolute inset-x-16 truncate text-center text-[15px] font-semibold transition-opacity duration-[var(--duration-fast)]",
          title === null && "opacity-0",
        )}
      >
        {title}
      </p>
      {hasArchitect && (
        <span aria-hidden data-architect-slot className="ml-auto size-11 shrink-0" />
      )}
    </header>
  );
}
