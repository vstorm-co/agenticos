"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";

import { SidebarPins } from "@/components/explore/catalog";
import { SidebarMore } from "@/components/layout/sidebar-more";
import { isActive, type NavGroup, type NavItem } from "@/lib/nav-sections";

/** In the bar under the thumb already. */
const IN_BAR = new Set(["chat", "inbox", "rooms"]);
/** Opened often enough on a phone to be a tile, though the desktop column waits with them. */
const TILES = new Set(["tables", "activity"]);

/** What the phone's More opens: a tile for each everyday page and one row for the rest. */
export function PhoneDestinations({
  groups,
  everything,
  onNavigate,
}: {
  groups: readonly NavGroup[];
  /** The person picked their own entries, so none of them waits behind another menu. */
  everything: boolean;
  onNavigate?: () => void;
}) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const items = groups.flatMap((group) => group.items).filter((item) => !IN_BAR.has(item.labelKey));
  const isTile = (item: NavItem) =>
    everything || item.rail || item.column || TILES.has(item.labelKey);
  return (
    <div className="flex flex-col gap-3">
      <ul className="grid grid-cols-3 gap-2">
        {items.filter(isTile).map((item) => (
          <li key={item.href}>
            <Link
              href={item.href}
              onClick={onNavigate}
              data-tour={item.dataTour}
              aria-current={isActive(pathname, item.href) ? "page" : undefined}
              className="phone-press bg-card active:bg-control aria-[current=page]:bg-control focus-visible:ring-ring flex h-22 flex-col items-center justify-center gap-2 rounded-2xl px-1 text-center outline-none focus-visible:ring-2"
            >
              <item.icon className="size-5.5 shrink-0" strokeWidth={1.75} aria-hidden />
              <span className="line-clamp-2 w-full text-xs leading-4 font-medium break-words">
                {t(item.labelKey)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <SidebarMore
        onNavigate={onNavigate}
        waiting={items.filter((item) => !isTile(item)).map((item) => item.labelKey)}
      />
      <SidebarPins onNavigate={onNavigate} />
    </div>
  );
}
