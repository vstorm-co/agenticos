import { prefersReducedMotion } from "@/lib/motion";

const FLIGHT_MS = 620;
/** A message that lands later than this was not the one just sent. */
const LAUNCH_MS = 2000;

interface Launch {
  text: string;
  left: number;
  top: number;
  at: number;
}

let launched: Launch | null = null;

/** Remember where the words stood in the composer as they were sent. */
export function launchMessage(text: string, words: Element | null | undefined): void {
  const place = words?.getBoundingClientRect();
  launched = place?.width
    ? { text, left: place.left, top: place.top, at: performance.now() }
    : null;
}

/**
 * Carry a message from the composer to its place in the conversation.
 *
 * A copy flies over the page and the message itself waits unseen, so nothing on
 * the way clips it, and the place it flies to is read on every frame: the
 * conversation scrolls to its end while the message is in the air. Does nothing
 * for any message but the one just sent, for one too tall to follow with the
 * eye, and for a reader who asked for less movement.
 */
export function landMessage(text: string, message: HTMLElement): (() => void) | undefined {
  const from = launched;
  if (from === null || from.text !== text) return undefined;
  launched = null;
  if (performance.now() - from.at > LAUNCH_MS || prefersReducedMotion()) return undefined;
  const size = message.getBoundingClientRect();
  if (!size.width || size.height > window.innerHeight / 3) return undefined;

  const copy = message.cloneNode(true) as HTMLElement;
  copy.setAttribute("aria-hidden", "true");
  copy.inert = true;
  copy.dataset.messageFlight = "";
  Object.assign(copy.style, {
    position: "fixed",
    left: "0",
    top: "0",
    width: `${size.width}px`,
    maxWidth: "none",
    margin: "0",
    zIndex: "40",
    pointerEvents: "none",
    // Moved on every frame: the row's own easing would drag behind.
    transition: "none",
  });
  const shown = message.style.visibility;
  message.style.visibility = "hidden";
  document.body.append(copy);

  const began = performance.now();
  let frame = 0;
  const end = () => {
    cancelAnimationFrame(frame);
    copy.remove();
    message.style.visibility = shown;
  };
  const step = () => {
    const share = Math.min(1, (performance.now() - began) / FLIGHT_MS);
    if (share === 1 || !message.isConnected) return end();
    const left = 1 - (1 - share) ** 4;
    const to = message.getBoundingClientRect();
    const x = from.left + (to.left - from.left) * left;
    const y = from.top + (to.top - from.top) * left;
    copy.style.transform = `translate(${x}px, ${y}px)`;
    copy.style.opacity = String(Math.min(1, 0.4 + share * 3));
    frame = requestAnimationFrame(step);
  };
  step();
  return end;
}
