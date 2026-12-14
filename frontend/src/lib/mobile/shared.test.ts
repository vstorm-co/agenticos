import { afterEach, describe, expect, it, vi } from "vitest";

import { ShellError } from "@/lib/desktop/shell";

import { parseShared, takeShared } from "./shared";

afterEach(() => {
  delete window.__TAURI__;
});

describe("parseShared", () => {
  it("reads nothing shared, and text with files as the composer takes them", async () => {
    expect(parseShared(null)).toBeNull();
    const shared = parseShared({
      text: "look",
      files: [{ name: "a.txt", mimeType: "text/plain", data: btoa("hi") }],
      refused: ["big.mov"],
    });
    expect(shared?.text).toBe("look");
    expect(shared?.refused).toEqual(["big.mov"]);
    expect(shared?.files[0]?.name).toBe("a.txt");
    expect(shared?.files[0]?.type).toBe("text/plain");
    expect(await shared?.files[0]?.text()).toBe("hi");
  });

  it.each([true, false])(
    "preserves binary attachments and rejects invalid data (native decoder %s)",
    async (native) => {
      const original = Object.getOwnPropertyDescriptor(Uint8Array, "fromBase64");
      const direct = vi.fn((data: string) => Uint8Array.from(atob(data), (c) => c.charCodeAt(0)));
      Object.defineProperty(Uint8Array, "fromBase64", {
        configurable: true,
        value: native ? direct : undefined,
      });
      try {
        const samples = [
          ["a.png", "image/png", "\x89PNG\r\n\x1a\n\x00\xff"],
          ["b.heic", "image/heic", "\x00\x00\x00\x18ftypheic\xff"],
          ["c.pdf", "application/pdf", "%PDF-1.7\n%\xe2\xe3\xcf\xd3"],
        ] as const;
        const files = samples.map(([name, mimeType, bytes]) => ({
          name,
          mimeType,
          data: btoa(bytes),
        }));
        const shared = parseShared({ text: "", refused: [], files });
        expect(direct).toHaveBeenCalledTimes(native ? 3 : 0);
        for (const [index, [name, type, bytes]] of samples.entries()) {
          const file = shared?.files[index];
          expect(file).toMatchObject({ name, type, size: bytes.length });
          if (!file) throw new Error(`Missing ${name}`);
          expect(new Uint8Array(await file.arrayBuffer())).toEqual(
            Uint8Array.from(bytes, (c) => c.charCodeAt(0)),
          );
        }
        expect(() =>
          parseShared({ text: "", refused: [], files: [{ ...files[0], data: "!invalid!" }] }),
        ).toThrow();
      } finally {
        if (original) Object.defineProperty(Uint8Array, "fromBase64", original);
        else Reflect.deleteProperty(Uint8Array, "fromBase64");
      }
    },
  );

  it("refuses a shape it does not know", () => {
    for (const value of [
      { text: "x", files: [{ name: "a" }], refused: [] },
      { text: "x", files: ["a"], refused: [] },
      { text: "x", files: [], refused: [1] },
      { files: [] },
      "x",
    ]) {
      expect(() => parseShared(value)).toThrow(ShellError);
    }
  });
});

describe("takeShared", () => {
  it("asks the app", async () => {
    const invoke = vi.fn(async () => null);
    window.__TAURI__ = { core: { invoke }, event: { listen: vi.fn() } };
    await expect(takeShared()).resolves.toBeNull();
    expect(invoke).toHaveBeenCalledWith("take_shared", undefined);
  });
});
