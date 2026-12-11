/** The Housekeeping page's tabs, in the order the page shows them. */
export const PAGE_TABS = ["review", "hidden", "history"] as const;

export type PageTab = (typeof PAGE_TABS)[number];

/** The tab a `?tab=` value names; anything else is To review, the page's first. */
export function parsePageTab(value: string | null): PageTab {
  return PAGE_TABS.find((tab) => tab === value) ?? "review";
}

/** A `?tab=` value older links carry, meaning To review filtered to what falls due this week. */
export const COMING_UP_TAB = "coming-up";
