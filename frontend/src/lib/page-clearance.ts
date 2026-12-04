/**
 * How much room there is under a page, as one class string.
 *
 * A token rather than a literal repeated at each site, for the reason
 * `dialog-sizes.ts` is a token file: two places declaring it is two answers, and
 * four of those is what #933 was. It is not on the scroll container - a page
 * overflows `DeploymentGate`'s `min-h-0` wrapper, so `main`'s padding edge stays
 * buried mid-content, measured at 0px below the last card at every width.
 *
 * The Architect lives in the phone header, so mobile needs only a small
 * content margin and the safe-area inset:
 * `viewportFit: "cover"` makes it 34px on a modern iPhone.
 *
 * From `md` up the Architect is a round button in the bottom-right corner, and
 * a page's last row - a pager, a Delete button, a table's footer - sat under
 * it. The room there is the button's footprint: `bottom-6` plus its `size-14`
 * face, `p-1` ring and border (`assistant-launcher.tsx`), less the frame's own
 * `my-2` margin, plus a gap - 5.5rem. Change one, change the other.
 *
 * Two places use it: `PageTransition`, for every page that scrolls in `main`,
 * and the maintenance screen, which `DeploymentGate` returns *instead of*
 * rendering that wrapper.
 */
export const PAGE_CLEARANCE = "pb-[calc(1rem+var(--safe-bottom))] md:pb-[5.5rem]";

/**
 * The room a page drawing its own bottom edge owes a phone's home indicator.
 *
 * For the pages `PageTransition` leaves to themselves - chat pins its composer
 * to the bottom of its own pane, so `PAGE_CLEARANCE` under it would be empty
 * space below the box. Only the safe-area inset: there is no bar under it.
 */
export const SAFE_AREA_CLEARANCE = "pb-[var(--safe-bottom)] lg:pb-0";
