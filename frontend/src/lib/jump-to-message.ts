/**
 * Scroll to a message in the open transcript and light it for a moment, so the
 * eye finds it. Answers whether the message was on the page to go to.
 */
export function jumpToMessage(messageId: string): boolean {
  const target = document.querySelector<HTMLElement>(
    `[data-message-id="${CSS.escape(messageId)}"]`,
  );
  if (!target) return false;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
  if (reducedMotion) return true;
  target.animate?.(
    [
      { backgroundColor: "var(--reply-flash, rgb(127 127 127 / 0.14))" },
      { backgroundColor: "transparent" },
    ],
    { duration: 1400, easing: "ease-out" },
  );
  return true;
}
