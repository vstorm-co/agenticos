"use client";

import { useDeferredValue, type ReactNode } from "react";
import { useConsoleRouter } from "@/hooks/use-console-router";
import dynamic from "next/dynamic";
import { ROUTES } from "@/lib/constants";
import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { PhoneRoutePrefetch } from "./phone-route-prefetch";
import { useTranslations } from "next-intl";
import { CodeXml, MessageCircle } from "lucide-react";
import { SidebarNav } from "@/components/layout/app-sidebar";
import { SidebarShell } from "@/components/layout/sidebar-shell";
import { BrandMark } from "@/components/branding/brand-mark";
import { Sheet, SheetClose, SheetContent, SheetHeader, SheetTitle } from "@/components/ui";
import { useBranding } from "@/components/branding/branding-provider";
import { NotificationBell } from "./notification-bell";
import { useResponsiveChatShell } from "./responsive-chat-shell";
import { useEdgeSwipe } from "@/hooks/use-edge-swipe";
import { useSidebarStore } from "@/stores";

const DrawerList = dynamic(() =>
  import("@/components/chat/conversation-sidebar").then((module) => module.ConversationSidebar),
);

function DrawerChats({ close }: { close: () => void }) {
  const router = useConsoleRouter();
  function visit(key: "with" | "id", id: string) {
    close();
    router.push(ROUTES.CHAT + "?" + new URLSearchParams({ [key]: id }));
  }
  return <DrawerList drawerVisit={visit} />;
}

/** The panel starts moving at the tap; what it holds is drawn while it does. */
function AfterPanel({ children }: { children: ReactNode }) {
  return useDeferredValue(true, false) ? children : null;
}

export function Sidebar() {
  const { appName } = useBranding();
  const t = useTranslations("nav");
  const { isOpen, open, close, drawerMode, setDrawerMode } = useSidebarStore();
  const phone = usePhoneLayout();
  const chatOnly = drawerMode === "chat";
  const path = stripLocale(usePathname());
  // A wide window's rooms keep their own list beside the page; a phone's drawer is
  // the same wherever it is opened.
  const showChats = chatOnly && (phone || path !== ROUTES.ROOM);
  const ModeIcon = chatOnly ? CodeXml : MessageCircle;
  const destination = chatOnly ? "developer" : "chat";
  const mountList = useResponsiveChatShell()?.mountDrawerList;
  useEdgeSwipe({ isOpen, open, close });

  return (
    <Sheet open={isOpen} onOpenChange={close}>
      {phone && !chatOnly && <PhoneRoutePrefetch />}
      <SheetContent
        side="left"
        className="w-[var(--phone-drawer-width)] p-0"
        focusContent
        edgeDrawer
        onEscapeKeyDown={(event) => {
          if (
            event.target instanceof HTMLElement &&
            event.target.closest("[data-conversation-rename]")
          )
            event.preventDefault();
        }}
      >
        <SheetHeader className="h-14 shrink-0 flex-row items-center gap-1 px-4">
          {/* The mark beside the name, as the bar it slides over and the
              desktop column both draw it. */}
          <SheetTitle className="me-auto flex items-center gap-2 text-sm font-bold tracking-tight">
            <BrandMark />
            {appName}
          </SheetTitle>
          <NotificationBell variant="icon" />
          <SheetClose onClick={close} />
        </SheetHeader>
        <AfterPanel>
          <SidebarShell
            onNavigate={close}
            drawer
            chatOnly={chatOnly}
            modeSwitch={
              <button
                type="button"
                data-drawer-mode={destination}
                onClick={() => setDrawerMode(destination)}
                className="text-muted-foreground hover:text-foreground group flex min-h-11 shrink-0 items-center rounded-full text-xs font-medium"
              >
                <span className="bg-control group-hover:bg-control-hover flex items-center gap-2 rounded-full px-3 py-2">
                  <ModeIcon className="size-4" aria-hidden />
                  {t(destination)}
                </span>
              </button>
            }
          >
            <SidebarNav
              onNavigate={close}
              chatOnly={chatOnly}
              embeddedChats={showChats && (!!mountList || phone)}
            />
            {showChats && (mountList || phone) && (
              <div
                ref={mountList}
                data-drawer-chats
                className="border-border/60 flex min-h-40 flex-1 flex-col border-t pt-2"
              >
                {!mountList && <DrawerChats close={close} />}
              </div>
            )}
          </SidebarShell>
        </AfterPanel>
      </SheetContent>
    </Sheet>
  );
}
