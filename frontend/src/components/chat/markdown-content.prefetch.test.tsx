import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// The renderer's chunk, as a record of when it was fetched: the factory runs
// the first time anything imports the module after the registry is reset.
const fetched = vi.hoisted(() => vi.fn());

// `vitest.setup.ts` makes every test run never idle; these put idleness back.
const neverIdle = window.requestIdleCallback;

beforeEach(() => {
  vi.resetModules();
  fetched.mockClear();
  vi.doMock("./markdown-content.impl", () => {
    fetched();
    return { MarkdownContent: ({ content }: { content: string }) => <p>Rendered: {content}</p> };
  });
});

afterEach(() => {
  window.requestIdleCallback = neverIdle;
  vi.restoreAllMocks();
});

it("fetches the renderer once the page is idle, before any message asks for it", async () => {
  let whenIdle: () => void = () => {};
  window.requestIdleCallback = (run) => {
    whenIdle = () => run({ didTimeout: false, timeRemaining: () => 50 });
    return 1;
  };

  await import("./markdown-content");
  await Promise.resolve();
  expect(fetched).not.toHaveBeenCalled();

  whenIdle();
  await vi.waitFor(() => expect(fetched).toHaveBeenCalledOnce());
});

it("waits a moment instead where the browser has no idle callback", async () => {
  Object.assign(window, { requestIdleCallback: undefined });
  const later = vi.spyOn(window, "setTimeout");

  await import("./markdown-content");
  const [run, delay] = later.mock.calls[0]!;
  later.mockRestore();
  expect(delay).toBe(200);
  expect(fetched).not.toHaveBeenCalled();

  (run as () => void)();
  await vi.waitFor(() => expect(fetched).toHaveBeenCalledOnce());
});

it("draws a message with the renderer once its chunk has loaded", async () => {
  const { MarkdownContent } = await import("./markdown-content");
  render(<MarkdownContent content="An answer" />);

  expect(await screen.findByText("Rendered: An answer")).toBeInTheDocument();
  expect(fetched).toHaveBeenCalledOnce();
});
