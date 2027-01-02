"use client";

import { useSyncExternalStore } from "react";
import { usePathname } from "next/navigation";
import { CircleHelp } from "lucide-react";
import { useTranslations } from "next-intl";

import { IconButton } from "@/components/ui";
import { stripLocale } from "@/lib/active-route";
import { pageHasSteps } from "@/lib/onboarding/tour";
// The specific module, not the `@/stores` barrel: PageHeader renders this on
// every dashboard page, and importing through the barrel would make every test
// that mocks `@/stores` (many do, partially) also have to stub this store.
import { useOnboardingStore } from "@/stores/onboarding-store";

/** Tailwind's `md`, where the header puts the button among its actions. */
const WIDE = "(min-width: 768px)";

function onWidthChange(changed: () => void): () => void {
  const query = window.matchMedia?.(WIDE);
  query?.addEventListener("change", changed);
  return () => query?.removeEventListener("change", changed);
}

// A browser without `matchMedia` gets the wide layout, as the server renders it.
const isWide = () => window.matchMedia?.(WIDE).matches ?? true;

/**
 * What replays this page's tips, or null on a page the walkthrough never stops at.
 * For a header that keeps the entry in its menu instead of drawing the button.
 */
export function usePageTips(): (() => void) | null {
  const pathname = usePathname();
  const openPage = useOnboardingStore((state) => state.openPage);
  // `?? "/"` because this renders in twenty headers rather than one page, and
  // `usePathname` is nullable outside a route — an error or not-found boundary
  // would otherwise take the whole header down on `stripLocale`'s first line.
  return pageHasSteps(stripLocale(pathname ?? "/")) ? openPage : null;
}

/**
 * Replays the current page's tips. Rendered by `PageHeader`, so it sits at the
 * top of every page — a persistent help affordance rather than a control wired
 * into each page by hand.
 *
 * It opens the tour in `"page"` mode, which shows only the highlights that live
 * on the page the reader is on, unchained from the rest of the walkthrough; the
 * tour component resolves *which* page from the current path.
 *
 * A page the registry holds no stop for gets no button, because a "?" that opens
 * and closes again is worse than no "?" at all — `/admin/*` and the component
 * playground are the two, both rendering `PageHeader` and neither walked. That
 * check is `pageHasSteps`, which is blind to permissions on purpose: the rest of
 * its dependencies stay a translator, the icon, a pathname and the store's
 * `openPage`, and it carries no permission query, because keeping the button this
 * thin is what lets it live in a header shared by twenty surfaces.
 *
 * A header that places it differently on a phone renders it twice and names the
 * width each copy is for, so only one is ever in the page.
 */
export function RestartTourButton({ at }: { at?: "narrow" | "wide" }) {
  const wide = useSyncExternalStore(onWidthChange, isWide, () => true);
  const t = useTranslations("onboarding");
  const showTips = usePageTips();

  if (showTips === null) return null;
  if (at !== undefined && (at === "wide") !== wide) return null;

  return (
    <IconButton
      aria-label={t("pageHelp")}
      title={t("pageHelp")}
      // The hint is permanent, deliberately: help on a page is worth offering on
      // every visit, not only until somebody first happens to take it. It stayed
      // in a coloured, slowly breathing state for exactly one press before, which
      // meant the affordance was invisible to anyone who had ever used it once.
      className="onboarding-help-hint"
      onClick={showTips}
    >
      <CircleHelp />
    </IconButton>
  );
}
