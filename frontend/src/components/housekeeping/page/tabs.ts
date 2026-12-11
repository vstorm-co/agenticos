/** The Housekeeping page's tabs, in the order the page shows them. */
export const PAGE_TABS = ["review", "coming-up", "hidden", "history"] as const;

export type PageTab = (typeof PAGE_TABS)[number];

/** The tab a `?tab=` value names; anything else is To review, the page's first. */
export function parsePageTab(value: string | null): PageTab {
  return PAGE_TABS.find((tab) => tab === value) ?? "review";
}
