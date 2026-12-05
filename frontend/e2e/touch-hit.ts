import { expect, type Locator } from "@playwright/test";

/**
 * The area a finger can hit on a touch screen.
 *
 * Controls keep their desktop size on a phone; `.touch-hit` (globals.css) adds an
 * invisible `::after` ring that takes the rest of a 44px target. The ring is part
 * of the control for hit testing, so the target is the control's own box grown
 * by that ring. A control without a ring is measured by its own box.
 *
 * Not a `.spec.ts`, so Playwright never collects it as a test file.
 */
export async function touchArea(control: Locator) {
  await expect(control).toBeVisible();
  return control.evaluate((element) => {
    const box = element.getBoundingClientRect();
    let { left, top, right, bottom } = box;
    const ring = getComputedStyle(element, "::after");
    const hasRing =
      ring.content !== "none" &&
      ring.content !== "normal" &&
      ring.position === "absolute" &&
      ring.pointerEvents !== "none";
    if (hasRing) {
      // An absolute ring's offsets are measured from the padding box.
      const paddingLeft = box.left + element.clientLeft;
      const paddingTop = box.top + element.clientTop;
      const offset = (value: string) => Number.parseFloat(value) || 0;
      left = Math.min(left, paddingLeft + offset(ring.left));
      top = Math.min(top, paddingTop + offset(ring.top));
      right = Math.max(right, paddingLeft + element.clientWidth - offset(ring.right));
      bottom = Math.max(bottom, paddingTop + element.clientHeight - offset(ring.bottom));
    }
    return {
      width: right - left,
      height: bottom - top,
      ring: hasRing,
      touch: matchMedia("(hover: none)").matches,
    };
  });
}

/** A 44px touch target, drawn or carried by an invisible `touch-hit` ring. */
export async function expectTouchTarget(control: Locator, minimum = 44) {
  const area = await touchArea(control);
  const message = `touch area of ${control}: ${JSON.stringify(area)}`;
  // Chromium can return 43.999998 for a 44px transformed box. Keep the target
  // requirement while comparing at a thousandth of a CSS pixel.
  expect(Math.round(area.width * 1000) / 1000, message).toBeGreaterThanOrEqual(minimum);
  expect(Math.round(area.height * 1000) / 1000, message).toBeGreaterThanOrEqual(minimum);
}
