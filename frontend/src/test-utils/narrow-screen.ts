import { vi } from "vitest";

/** Answers media queries as a screen `width` pixels wide would. Restore with the returned call. */
export function onNarrowScreen(width = 900): () => void {
  const wide = window.matchMedia;
  window.matchMedia = vi.fn((query: string) => ({
    matches: width <= Number(/max-width: ([\d.]+)px/.exec(query)?.[1] ?? 0),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
  return () => {
    window.matchMedia = wide;
  };
}
