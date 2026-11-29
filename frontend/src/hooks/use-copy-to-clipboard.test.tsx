import { act, renderHook, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useCopyToClipboard } from "./use-copy-to-clipboard";

const originalExecCommand = Object.getOwnPropertyDescriptor(document, "execCommand");

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  if (originalExecCommand) {
    Object.defineProperty(document, "execCommand", originalExecCommand);
  } else {
    Reflect.deleteProperty(document, "execCommand");
  }
});

it("copies selected text inside a dialog without the Clipboard API and restores focus", async () => {
  vi.stubGlobal("navigator", {});
  const value = "https://example.test/webhook";
  const execCommand = vi.fn(() => {
    const field = screen.getByRole("dialog").querySelector("textarea");
    expect(field).not.toBeNull();
    expect(document.activeElement).toBe(field);
    expect(field?.value).toBe(value);
    expect(field?.selectionStart).toBe(0);
    expect(field?.selectionEnd).toBe(value.length);
    return true;
  });
  Object.defineProperty(document, "execCommand", { configurable: true, value: execCommand });
  const { result } = renderHook(() => useCopyToClipboard(), {
    wrapper: ({ children }) => (
      <div role="dialog">
        <button type="button">Copy</button>
        {children}
      </div>
    ),
  });
  const button = screen.getByRole("button", { name: "Copy" });
  button.focus();

  await act(async () => {
    expect(await result.current.copy(value)).toBe(true);
  });

  expect(execCommand).toHaveBeenCalledExactlyOnceWith("copy");
  expect(result.current.copied).toBe(true);
  expect(document.querySelector("textarea")).toBeNull();
  expect(button).toHaveFocus();
});

it("does not try the legacy API when the modern API denies copying", async () => {
  const writeText = vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError"));
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const execCommand = vi.fn().mockReturnValue(true);
  Object.defineProperty(document, "execCommand", { configurable: true, value: execCommand });
  const { result } = renderHook(() => useCopyToClipboard());

  await act(async () => {
    expect(await result.current.copy("Draft")).toBe(false);
  });

  expect(writeText).toHaveBeenCalledExactlyOnceWith("Draft");
  expect(execCommand).not.toHaveBeenCalled();
  expect(result.current.copied).toBe(false);
  expect(document.querySelector("textarea")).toBeNull();
});

it("cleans up and restores focus when legacy copying throws", async () => {
  vi.stubGlobal("navigator", {});
  const execCommand = vi.fn(() => {
    throw new DOMException("Denied", "NotAllowedError");
  });
  Object.defineProperty(document, "execCommand", { configurable: true, value: execCommand });
  const { result } = renderHook(() => useCopyToClipboard(), {
    wrapper: ({ children }) => (
      <>
        <button type="button">Copy</button>
        {children}
      </>
    ),
  });
  const button = screen.getByRole("button", { name: "Copy" });
  button.focus();

  await act(async () => {
    expect(await result.current.copy("Draft")).toBe(false);
  });

  expect(execCommand).toHaveBeenCalledExactlyOnceWith("copy");
  expect(result.current.copied).toBe(false);
  expect(document.querySelector("textarea")).toBeNull();
  expect(button).toHaveFocus();
});

it("reports failure without creating a temporary field when neither copy API is available", async () => {
  vi.stubGlobal("navigator", {});
  Object.defineProperty(document, "execCommand", { configurable: true, value: undefined });
  const { result } = renderHook(() => useCopyToClipboard());
  const createElement = vi.spyOn(document, "createElement");
  try {
    await act(async () => {
      expect(await result.current.copy("Draft")).toBe(false);
    });
    expect(result.current.copied).toBe(false);
    expect(createElement).not.toHaveBeenCalledWith("textarea");
  } finally {
    createElement.mockRestore();
  }
});

it("cancels feedback when the copied card unmounts", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  const { result, unmount } = renderHook(() => useCopyToClipboard());
  await act(async () => {
    expect(await result.current.copy("Draft")).toBe(true);
  });
  expect(result.current.copied).toBe(true);
  expect(vi.getTimerCount()).toBe(1);
  unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("does not schedule feedback when an asynchronous copy finishes after unmount", async () => {
  vi.useFakeTimers();
  const { promise: written, resolve: finish } = Promise.withResolvers<void>();
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn(() => written) } });
  const { result, unmount } = renderHook(() => useCopyToClipboard());
  const copied = result.current.copy("Draft");
  unmount();
  finish();
  expect(await copied).toBe(true);
  expect(vi.getTimerCount()).toBe(0);
});

it("restarts feedback for a new copy and clears it once", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  const { result } = renderHook(() => useCopyToClipboard(100));
  await act(async () => {
    await result.current.copy("One");
  });
  act(() => vi.advanceTimersByTime(50));
  await act(async () => {
    await result.current.copy("Two");
  });
  act(() => vi.advanceTimersByTime(50));
  expect(result.current.copied).toBe(true);
  act(() => vi.advanceTimersByTime(50));
  expect(result.current.copied).toBe(false);
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["rich", "plain", "legacy", "unsupported"] as const)(
  "copies the available rich or plain representation (mode=%s)",
  async (mode) => {
    class Item implements ClipboardItem {
      readonly presentationStyle = "unspecified";
      readonly types: readonly string[];
      constructor(private readonly content: Record<string, Blob>) {
        this.types = Object.keys(content);
      }
      async getType(type: string): Promise<Blob> {
        const blob = this.content[type];
        if (!blob) throw new TypeError("Unknown clipboard representation");
        return blob;
      }
    }
    vi.stubGlobal("ClipboardItem", mode === "unsupported" ? undefined : Item);
    const write = vi.fn(async (items: ClipboardItem[]): Promise<void> => {
      expect(items).toHaveLength(1);
      const [item] = items;
      expect(item?.types).toEqual(["text/plain", "text/html"]);
      const plain = await item?.getType("text/plain");
      const html = await item?.getType("text/html");
      expect(plain?.type).toBe("text/plain");
      expect(plain?.size).toBe(5);
      expect(html?.type).toBe("text/html");
      expect(html?.size).toBe(12);
    });
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal(
      "navigator",
      mode === "legacy"
        ? {}
        : {
            clipboard: mode === "rich" ? { write } : { writeText },
          },
    );
    const execCommand = vi.fn().mockReturnValue(true);
    Object.defineProperty(document, "execCommand", { configurable: true, value: execCommand });
    const { result } = renderHook(() => useCopyToClipboard());
    await act(async () => {
      expect(await result.current.copy("Draft", "<b>Draft</b>")).toBe(true);
    });
    expect(result.current.copied).toBe(true);
    if (mode === "rich") expect(write).toHaveBeenCalledTimes(1);
    else expect(write).not.toHaveBeenCalled();
    if (mode === "plain" || mode === "unsupported")
      expect(writeText).toHaveBeenCalledExactlyOnceWith("Draft");
    else expect(writeText).not.toHaveBeenCalled();
    expect(execCommand).toHaveBeenCalledTimes(mode === "legacy" ? 1 : 0);
    expect(document.querySelector("textarea")).toBeNull();
  },
);

it("cleans up the temporary copy field when focus belongs to an SVG canvas", async () => {
  vi.stubGlobal("navigator", {});
  Object.defineProperty(document, "execCommand", { configurable: true, value: () => true });
  const canvas = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  canvas.setAttribute("tabindex", "0");
  document.body.append(canvas);
  canvas.focus();
  expect(document.activeElement).toBe(canvas);
  const { result } = renderHook(() => useCopyToClipboard());
  try {
    await act(async () => {
      expect(await result.current.copy("Selected node")).toBe(true);
    });
    expect(result.current.copied).toBe(true);
    expect(document.querySelector("textarea")).toBeNull();
  } finally {
    canvas.remove();
  }
});
