import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePublicForm } from "./use-public-form";

const { send } = vi.hoisted(() => ({ send: vi.fn() }));
vi.mock("@/components/public-config/public-config-provider", () => ({
  usePublicConfig: () => ({ apiUrl: "https://api.example" }),
}));
vi.mock("@/lib/public-form", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/public-form")>()),
  sendPublicForm: send,
}));

describe("the public page's form relay", () => {
  // The frame's window is this one, so a message from "the page" has a real source.
  const frame = { current: { contentWindow: window } as unknown as HTMLIFrameElement };
  const page = { postMessage: vi.fn() };
  const ask = (data: Record<string, unknown>, source: MessageEventSource | null = window) =>
    act(() => {
      window.dispatchEvent(new MessageEvent("message", { data, source }));
    });
  const options = { frame, nonce: "n1", publicKey: "key", version: 3, enabled: true };

  beforeEach(() => {
    send.mockReset();
    page.postMessage = vi.spyOn(window, "postMessage").mockImplementation(() => {});
  });
  afterEach(() => vi.restoreAllMocks());

  it("sends the values, shows them, and tells the page the outcome", async () => {
    send.mockResolvedValue({ status: "sent" });
    const { result } = renderHook(() => usePublicForm({ ...options, password: "pw" }));

    ask({ type: "agenticos:submit", n: "n1", id: "s1", values: { name: "Ada" } });

    expect(result.current.sent).toEqual({ text: "name: Ada", result: null });
    await waitFor(() =>
      expect(page.postMessage).toHaveBeenCalledWith(
        { type: "agenticos:submit-result", n: "n1", id: "s1", status: "sent" },
        "*",
      ),
    );
    expect(send).toHaveBeenCalledWith("https://api.example", "key", {
      version: 3,
      values: { name: "Ada" },
      password: "pw",
    });
    expect(result.current.sent).toEqual({ text: "name: Ada", result: { status: "sent" } });
    act(() => result.current.dismiss());
    expect(result.current.sent).toBeNull();
  });

  it("answers busy while one is on its way, and refuses values that are no object", async () => {
    let finish: (value: unknown) => void = () => {};
    send.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    renderHook(() => usePublicForm(options));

    ask({ type: "agenticos:submit", n: "n1", id: "s1", values: { name: "Ada" } });
    ask({ type: "agenticos:submit", n: "n1", id: "s2", values: { name: "Eve" } });

    expect(page.postMessage).toHaveBeenCalledWith(
      { type: "agenticos:submit-result", n: "n1", id: "s2", status: "busy" },
      "*",
    );
    expect(send).toHaveBeenCalledTimes(1);
    await act(async () => finish({ status: "sent" }));

    ask({ type: "agenticos:submit", n: "n1", id: "s3", values: ["Ada"] });
    expect(page.postMessage).toHaveBeenCalledWith(
      { type: "agenticos:submit-result", n: "n1", id: "s3", status: "invalid_input" },
      "*",
    );
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("sends nothing for a page without a form, another frame or another load", () => {
    renderHook(() => usePublicForm({ ...options, enabled: false }));
    ask({ type: "agenticos:submit", n: "n1", id: "s1", values: { name: "Ada" } });
    const { unmount } = renderHook(() => usePublicForm(options));
    ask({ type: "agenticos:submit", n: "n1", id: "s1", values: { name: "Ada" } }, null);
    ask({ type: "agenticos:submit", n: "n0", id: "s1", values: { name: "Ada" } });
    unmount();

    expect(send).not.toHaveBeenCalled();
    expect(page.postMessage).not.toHaveBeenCalled();
  });
});
