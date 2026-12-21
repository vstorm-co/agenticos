import type { DictationSend } from "@/lib/dictation-api";
import { clientUuid } from "@/lib/ids";
import { invokeShell } from "@/lib/desktop/shell";
import { WAV_HEADER_BYTES, WAV_TYPE } from "@/lib/wav-encoder";

export class SpeechError extends Error {
  constructor(readonly reason: "speech_denied" | "empty" | "timeout" | "provider_error") {
    super(reason);
  }
}

// FileReader encodes the PCM in native code without spreading hundreds of
// thousands of samples into one JS call. Speech expects no WAV header.
function samples(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = reader.result;
      if (typeof value !== "string" || !value.includes(","))
        reject(new SpeechError("provider_error"));
      else resolve(value.slice(value.indexOf(",") + 1));
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob.slice(WAV_HEADER_BYTES));
  });
}

/** Only an iOS shell that advertises Speech receives samples, never a server URL. */
export const dictateOnIOS: DictationSend = async (recording, _seconds, signal) => {
  signal.throwIfAborted();
  if (recording.type !== WAV_TYPE || recording.size <= WAV_HEADER_BYTES)
    throw new SpeechError("empty");
  const pcm = await samples(recording);
  signal.throwIfAborted();
  const id = clientUuid();
  const cancel = () => {
    void invokeShell("ios_dictation", { request: { action: "cancel", id } }).catch(
      // i18n-exempt: a developer diagnostic, never shown to the user
      (error: unknown) => console.warn("Could not cancel iOS dictation", error),
    );
  };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    const reply = await invokeShell("ios_dictation", {
      request: { action: "transcribe", id, pcm },
    });
    signal.throwIfAborted();
    if (reply && typeof reply === "object" && "status" in reply) {
      switch (reply.status) {
        case "ready":
          if ("text" in reply && typeof reply.text === "string" && reply.text.trim())
            return reply.text;
          break;
        case "cancelled":
          throw new DOMException("", "AbortError");
        case "denied":
          throw new SpeechError("speech_denied");
        case "empty":
        case "timeout":
          throw new SpeechError(reply.status);
      }
    }
    throw new SpeechError("provider_error");
  } finally {
    signal.removeEventListener("abort", cancel);
  }
};
