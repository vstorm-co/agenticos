"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { Ellipsis, SquarePen, type LucideIcon } from "lucide-react";

import { InboxCount } from "@/components/inbox/inbox-count";
import { UnreadChatsCount, UnreadRoomsCount } from "@/components/inbox/unread-count";
import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import { useRoomsEnabled } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { stripLocale } from "@/lib/active-route";
import { ROUTES } from "@/lib/constants";
import { glideOrJump } from "@/lib/motion";
import { NAV_GROUPS, isActive, presentedNavigation } from "@/lib/nav-sections";
import { cn } from "@/lib/utils";
import { useConversationStore, useSidebarStore } from "@/stores";

const ENTRY =
  "phone-press relative flex h-13.5 min-w-0 flex-col items-center justify-center gap-0.5 rounded-[1.625rem] px-1 text-xs leading-tight font-medium text-muted-foreground transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring [&_svg]:size-5.5";
const CURRENT = "bg-control text-foreground";

/** The open tab tapped again returns to the top of its page, as a phone's own apps do. */
function backToTop() {
  const main = document.getElementById("main");
  const list = main?.querySelector<HTMLElement>("[data-tab-scroller]") ?? main;
  list?.scrollTo({ top: 0, behavior: glideOrJump() });
}

/** The sidebar's own entry, so a destination keeps one icon, name and permission. */
function destination(labelKey: string) {
  const item = NAV_GROUPS.flatMap((group) => group.items).find(
    (entry) => entry.labelKey === labelKey,
  );
  // i18n-exempt: a developer error for a renamed entry, not interface copy
  if (!item) throw new Error(`The navigation has no "${labelKey}" entry.`);
  return item;
}

const BEFORE = [destination("chat"), destination("inbox")];
const AFTER = [destination("rooms")];

/**
 * The phone's navigation under the thumb: the places opened every day, a new
 * chat in the middle and the full drawer behind More.
 *
 * An open conversation or room has no bar: its composer owns that edge, and the chat's
 * own top carries the menu. While somebody types the stylesheet takes the bar
 * away with the room it holds (`[data-phone-nav]` in `globals.css`).
 */
export function PhoneNavBar() {
  const phone = usePhoneLayout();
  const pathname = stripLocale(usePathname());
  const reading = useConversationStore((state) => state.currentConversationId !== null);
  // A room keeps its conversation in a scope of its own; the address says which is open.
  const search = useSearchParams();
  const inRoom = search.has("id") && pathname === ROUTES.ROOM;
  // A filtered page goes back to its plain address; only then is there a top to return to.
  const filtered = search.size > 0;
  const { isOpen, open } = useSidebarStore();
  const { can } = usePermissions();
  const { navigation } = useConsolePresentation();
  const roomsEnabled = useRoomsEnabled();
  const t = useTranslations("nav");
  const home = useTranslations("workspaceHome");
  if (!phone || inRoom || (pathname === ROUTES.CHAT && reading)) return null;

  // The sidebar's rule: what the organization or the person left out is left out here.
  const presented = new Set(
    presentedNavigation(NAV_GROUPS, navigation).flatMap((group) =>
      group.items.map((item) => item.labelKey),
    ),
  );
  const entry = ({ labelKey, href, icon: Icon, permission, count }: (typeof BEFORE)[number]) =>
    !presented.has(labelKey) ||
    (labelKey === "rooms" && !roomsEnabled) ||
    (permission && !can(permission)) ? null : (
      <Link
        key={href}
        href={href}
        aria-current={isActive(pathname, href) ? "page" : undefined}
        onClick={(event) => {
          if (pathname !== href || filtered) return;
          event.preventDefault();
          backToTop();
        }}
        className={cn(ENTRY, isActive(pathname, href) && CURRENT)}
      >
        <Glyph icon={Icon} />
        <span className="max-w-full truncate">{t(labelKey)}</span>
        <span className="absolute top-0.5 left-1/2 ms-1.5 flex">
          {count === "inbox" && <InboxCount collapsed={false} />}
          {count === "chat" && <UnreadChatsCount collapsed={false} />}
          {count === "rooms" && <UnreadRoomsCount collapsed={false} />}
        </span>
      </Link>
    );

  return (
    <nav data-phone-nav aria-label={t("primary")} className="md:hidden">
      {BEFORE.map(entry)}
      <Link
        href={`${ROUTES.CHAT}?new=workspace`}
        aria-label={home("newChat")}
        className="pressable-icon bg-primary text-primary-foreground focus-visible:outline-ring mx-auto flex size-13 shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 [&_svg]:size-5.5"
      >
        <SquarePen aria-hidden />
      </Link>
      {AFTER.map(entry)}
      <button
        type="button"
        onClick={open}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        className={ENTRY}
      >
        <Glyph icon={Ellipsis} />
        <span className="max-w-full truncate">{t("more")}</span>
      </button>
    </nav>
  );
}

function Glyph({ icon: Icon }: { icon: LucideIcon }) {
  return <Icon strokeWidth={1.75} aria-hidden />;
}
