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
  // A menu grows into place; measured on the way it is a pixel short.
  await control.evaluate((element) =>
    Promise.allSettled(
      document
        .getAnimations()
        .filter(({ effect }) => {
          const target = effect instanceof KeyframeEffect ? effect.target : null;
          return (
            target?.contains(element) &&
            effect?.getComputedTiming().endTime !== Number.POSITIVE_INFINITY
          );
        })
        .map((animation) => animation.finished),
    ).then(() => undefined),
  );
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
      // An absolute ring is placed from the padding box, and where it ends is read from
      // its own size: `clientWidth` is a whole number, which a control's width often is not.
      const paddingLeft = box.left + element.clientLeft;
      const paddingTop = box.top + element.clientTop;
      const offset = (value: string) => Number.parseFloat(value) || 0;
      left = Math.min(left, paddingLeft + offset(ring.left));
      top = Math.min(top, paddingTop + offset(ring.top));
      right = Math.max(right, paddingLeft + offset(ring.left) + offset(ring.width));
      bottom = Math.max(bottom, paddingTop + offset(ring.top) + offset(ring.height));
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

/**
 * Whether a control's own content fits its box. The `touch-hit` ring is an
 * absolute child of the control, so it counts as the control's overflow; the
 * control stops being its containing block while this measures, and only what
 * it draws is compared.
 */
export async function contentFits(control: Locator) {
  return control.evaluate((element) => {
    if (!(element instanceof HTMLElement)) return element.scrollWidth <= element.clientWidth;
    const position = element.style.position;
    element.style.position = "static";
    const fits = element.scrollWidth <= element.clientWidth;
    element.style.position = position;
    return fits;
  });
}
