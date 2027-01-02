/**
 * Switch a Radix tab from script, by its trigger element.
 *
 * A `Tabs.Trigger` selects on a primary-button `mousedown` and, in the automatic
 * activation mode this app's tabs use, on `focus` — never on a bare
 * `HTMLElement.click()`, which dispatches only a `click` event and moves no
 * focus. So a script clicking a tab did nothing: the panel stayed unmounted and
 * whatever waited for a control inside it - the walkthrough's next spotlight, the
 * Architect's pointer - hunted a target that never appeared. Firing both what
 * Radix listens to (a `mousedown`, and focus) covers either activation mode.
 * `preventScroll` because the caller does the scrolling; a second one here only
 * fights it.
 *
 * `moveFocus: false` leaves focus where it is when switching a tab and relies
 * on the `mousedown` alone, which selects a Radix tab in either mode: for a
 * caller whose reader is typing elsewhere, such as in the Architect's panel. It
 * does not apply to a popover, which moves focus into itself as it opens.
 *
 * Shared by the onboarding walkthrough and the Architect's "show me where"
 * (`assistant-highlight.ts`), so the two cannot drift apart again.
 */
export function activateTab(
  trigger: HTMLElement,
  { moveFocus = true }: { moveFocus?: boolean } = {},
): void {
  const isTab = trigger.getAttribute("role") === "tab";
  // driver.js marks whatever it highlights as an expanded dialog, so Radix's own state
  // says whether a popover or a menu is open. Links and menu items still need a click
  // to open their section, even when marked as expanded.
  const state = trigger.getAttribute("data-state") ?? trigger.getAttribute("aria-expanded");
  if (!isTab && !trigger.matches('a[href], [role="menuitem"]') && /^(open|true)$/.test(state ?? ""))
    return;
  // Only a Radix tab selects on a press. A popover's trigger - the chat's settings,
  // whose stops sit inside it - or a wizard's step button opens on a click, and
  // pressing one left the walk waiting out its timeout for a section that never
  // opened. driver.js marks a tab it highlights `aria-haspopup`, so the role, not
  // that attribute, says which this is.
  // A dropdown menu is the third kind: it opens on the pointer going down, which a
  // popover ignores, and does nothing on the click.
  if (!isTab) {
    trigger.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0 }));
    trigger.click();
    return;
  }
  trigger.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  if (moveFocus) trigger.focus({ preventScroll: true });
}
