import { clientUuid } from "./ids";
import { useAuthStore } from "@/stores";
import { ApiError, SessionChangedError } from "./api-error";
import { postWithProgress } from "./upload-with-progress";

const PART_BYTES = 8 * 1024 * 1024;
export const DIRECT_UPLOAD_BYTES = 100 * 1024 * 1024;
type Progress = Parameters<typeof postWithProgress>[2];

const RETRY_DELAYS_MS = [500, 1500, 4000];

/** Staging accepts an exact replay. Publication can succeed even when its response is lost. */
async function sendPart(send: () => Promise<unknown>, final: boolean): Promise<unknown> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await send();
    } catch (error) {
      const delay = RETRY_DELAYS_MS[attempt];
      if (
        final ||
        delay === undefined ||
        !(error instanceof ApiError) ||
        ![0, 408, 429, 500, 502, 503, 504].includes(error.status)
      )
        throw error;
      const wait = Math.max(delay, (error.retryAt ?? 0) - Date.now());
      if (wait > 60_000) throw error;
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
}

function acknowledgement(value: unknown, expected: number): string | null {
  if (
    typeof value !== "object" ||
    value === null ||
    !("received" in value) ||
    value.received !== expected ||
    !("path" in value) ||
    typeof value.path !== "string" ||
    !value.path
  )
    return null;
  return value.path;
}

/** One request in flight. A lost acknowledgement can only replay the same slice. */
export async function uploadWorkspaceFile(
  endpoint: string,
  file: File,
  path: string,
  progress: Progress,
): Promise<string> {
  const id = clientUuid();
  const generation = useAuthStore.getState().sessionGeneration;
  const sameSession = () => useAuthStore.getState().sessionGeneration === generation;
  let offset = 0;
  let last = -1;
  let destination = "";
  const report = (percent: number) => {
    if (percent > last) {
      last = percent;
      progress.onPercent(percent);
    }
  };
  function body(end: number, cancel = false) {
    const form = new FormData();
    form.set("upload_id", id);
    form.set("size", String(file.size));
    form.set("offset", String(offset));
    form.set("path", path);
    if (cancel) form.set("cancel", "true");
    form.set("file", file.slice(offset, end), "part");
    return form;
  }

  try {
    report(0);
    while (offset < file.size) {
      const end = Math.min(file.size, offset + PART_BYTES);
      const form = body(end);
      const result = await sendPart(async () => {
        if (!sameSession()) throw new SessionChangedError();
        return postWithProgress(endpoint, form, {
          ...progress,
          onPercent: (value) => {
            const sent = offset + ((value ?? 0) * (end - offset)) / 100;
            report(Math.min(99, Math.floor((100 * sent) / file.size)));
          },
        });
      }, end === file.size);
      const saved = acknowledgement(result, end);
      if (!saved || (destination && destination !== saved)) throw new Error(progress.failed);
      destination = saved;
      offset = end;
    }
  } catch (error) {
    // A replacement session must never send a part or cancel another user's upload.
    if (
      !sameSession() ||
      error instanceof SessionChangedError ||
      (error instanceof ApiError && error.status === 401)
    )
      throw error;
    // The original failure is the one the user can act on. Abandoned staging
    // also expires on the next transfer if the connection itself went away.
    await postWithProgress(endpoint, body(offset, true), {
      ...progress,
      onPercent: () => {},
    }).catch(() => undefined);
    throw error;
  }
  report(100);
  return destination;
}
