import { beforeEach, expect, it, vi } from "vitest";
import { invokeShell, parseShellInfo } from "@/lib/desktop/shell";
import { wavBlob } from "@/lib/wav-encoder";
import { dictateOnIOS } from "./dictation";

vi.mock("@/lib/desktop/shell", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/desktop/shell")>()),
  invokeShell: vi.fn(),
}));

const app = { platform: "ios", version: "0.1.0", window: "main", vibrancy: false };
const invoke = vi.mocked(invokeShell);
const record = (signal = new AbortController().signal) =>
  dictateOnIOS(wavBlob([new Uint8Array([0, 1, 2, 3]).buffer]), 1, signal, vi.fn());
beforeEach(() => {
  invoke.mockReset();
});

it("requires the iOS shell to advertise support", () => {
  expect(parseShellInfo(app)?.nativeDictation).toBeUndefined();
  expect(parseShellInfo({ ...app, nativeDictation: true })?.nativeDictation).toBe(true);
  expect(
    parseShellInfo({ ...app, platform: "android", nativeDictation: true })?.nativeDictation,
  ).toBeUndefined();
});

it("passes just the audio samples to Speech and gets the dictated draft", async () => {
  invoke.mockResolvedValue({ status: "ready", text: "Dzień dobry" });
  await expect(record()).resolves.toBe("Dzień dobry");
  expect(invoke).toHaveBeenCalledWith("ios_dictation", {
    request: { action: "transcribe", id: expect.any(String), pcm: "AAECAw==" },
  });
});

it.each([
  ["denied", "speech_denied"],
  ["timeout", "timeout"],
  ["empty", "empty"],
  ["ready", "provider_error"],
  ["unavailable", "provider_error"],
])("reports %s without sending the recording elsewhere", async (status, reason) => {
  invoke.mockResolvedValue({ status });
  await expect(record()).rejects.toMatchObject({ reason });
  expect(invoke).toHaveBeenCalledTimes(1);
});

it("cancels the same recording and discards a late result", async () => {
  const controller = new AbortController();
  invoke
    .mockImplementationOnce(async () => {
      controller.abort();
      return { status: "ready", text: "stale" };
    })
    .mockResolvedValue({ status: "cancelled" });
  await expect(record(controller.signal)).rejects.toMatchObject({ name: "AbortError" });
  expect(invoke).toHaveBeenCalledTimes(2);
  const cancel = invoke.mock.calls[1]?.[1]?.request;
  expect(cancel).toMatchObject({ action: "cancel", id: expect.any(String) });
  if (!cancel || typeof cancel !== "object" || !("id" in cancel))
    throw new Error("Missing recording id");
  expect(invoke.mock.calls[0]?.[1]?.request).toMatchObject({ action: "transcribe", id: cancel.id });
});
