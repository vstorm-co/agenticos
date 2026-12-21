import { afterEach, beforeEach, expect, it, vi } from "vitest";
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
afterEach(() => {
  vi.restoreAllMocks();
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

it("refuses a header-only WAV or another audio format before invoking Speech", async () => {
  for (const blob of [wavBlob([]), new Blob([new Uint8Array(64)], { type: "audio/webm" })]) {
    await expect(
      dictateOnIOS(blob, 1, new AbortController().signal, vi.fn()),
    ).rejects.toMatchObject({
      reason: "empty",
    });
  }
  expect(invoke).not.toHaveBeenCalled();
});

it("rejects malformed or unreadable samples before invoking Speech", async () => {
  vi.spyOn(FileReader.prototype, "result", "get").mockReturnValueOnce("missing separator");
  await expect(record()).rejects.toMatchObject({ reason: "provider_error" });
  const error = new DOMException("Read failed", "NotReadableError");
  vi.spyOn(FileReader.prototype, "error", "get").mockReturnValue(error);
  vi.spyOn(FileReader.prototype, "readAsDataURL").mockImplementation(function (this: FileReader) {
    this.dispatchEvent(new ProgressEvent("error"));
  });
  await expect(record()).rejects.toBe(error);
  expect(invoke).not.toHaveBeenCalled();
});

it("treats native cancellation as an abort without sending another request", async () => {
  invoke.mockResolvedValue({ status: "cancelled" });
  await expect(record()).rejects.toMatchObject({ name: "AbortError" });
  expect(invoke).toHaveBeenCalledOnce();
});

it("keeps the original abort when the native cancel command fails", async () => {
  const controller = new AbortController();
  const warning = vi.spyOn(console, "warn").mockImplementation(() => {});
  const error = new Error("Bridge disconnected");
  invoke
    .mockImplementationOnce(async () => {
      controller.abort();
      return { status: "ready", text: "stale" };
    })
    .mockRejectedValueOnce(error);
  await expect(record(controller.signal)).rejects.toMatchObject({ name: "AbortError" });
  expect(warning).toHaveBeenCalledExactlyOnceWith("Could not cancel iOS dictation", error);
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
