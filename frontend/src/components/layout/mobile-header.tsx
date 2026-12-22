"use client";

import { usePathname } from "next/navigation";

import { useAssistant } from "@/hooks/use-assistant";
import { useScrolledTitle } from "@/hooks/use-scrolled-title";
import { pageOf } from "@/lib/assistant-bubbles";
import { cn } from "@/lib/utils";

/**
 * What a phone page carries above its title: the way back, the Architect, and
 * the title itself once it has scrolled away. The menu is in `PhoneNavBar`.
 * With neither button the row takes no room, and only the title comes to it.
 */
export function MobileHeader() {
  const pathname = usePathname();
  const page = pageOf(pathname);
  const onChat = page.startsWith("/chat") || page === "/room";
  const title = useScrolledTitle(pathname, !onChat);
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
        !hasArchitect &&
          "has-[#mobile-back-slot:empty]:absolute has-[#mobile-back-slot:empty]:inset-x-0",
        !hasArchitect && title === null && "has-[#mobile-back-slot:empty]:hidden",
      )}
    >
      <div id="mobile-back-slot" className="min-w-0 empty:hidden" />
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
