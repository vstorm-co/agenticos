/**
 * Whether the device cannot hover - a phone or a tablet. The same question the
 * stylesheet's `touch:` variant asks, for the few decisions made in script, such
 * as not focusing a field (and so opening the keyboard) when a dialog opens.
 */
export function prefersTouch(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(hover: none)").matches === true;
}
