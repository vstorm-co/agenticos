import { afterEach, describe, expect, it, vi } from "vitest";

import { openAttachSheet } from "./attach";

afterEach(() => {
  delete window.__TAURI__;
});

describe("the phone app's attach commands", () => {
  it("opens only the requested picker and reads the selected file", async () => {
    const invoke = vi.fn(async (command: string) =>
      command === "attach_sheet"
        ? {
            text: "",
            files: [{ name: "a.png", mimeType: "image/png", data: btoa("x") }],
            refused: [],
          }
        : null,
    );
    window.__TAURI__ = { core: { invoke }, event: { listen: vi.fn() } };
    expect((await openAttachSheet("photos"))?.files[0]?.name).toBe("a.png");
    expect(invoke).toHaveBeenCalledTimes(1);
    expect(invoke).toHaveBeenCalledWith("attach_sheet", { source: "photos" });
  });
});
