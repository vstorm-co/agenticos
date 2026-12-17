import { afterEach, describe, expect, it, vi } from "vitest";

import { useAuthStore, useOrgStore } from "@/stores";
import { ApiError } from "./api-client";
import { SessionChangedError } from "./api-error";
import { uploadWorkspaceFile } from "./workspace-upload";
import { postWithProgress } from "./upload-with-progress";

/** An XMLHttpRequest that answers as the test says, and records what it was sent. */
class FakeXhr {
  static last: FakeXhr | null = null;
  status = 0;
  responseText = "";
  headers: Record<string, string> = {};
  opened: [string, string] | null = null;
  sent: unknown = null;
  upload: {
    onprogress: ((event: ProgressEvent) => void) | null;
    onload: (() => void) | null;
  } = { onprogress: null, onload: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor() {
    FakeXhr.last = this;
  }
  open(method: string, url: string) {
    this.opened = [method, url];
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  getAllResponseHeaders() {
    return "content-type: application/json";
  }
  send(body: unknown) {
    this.sent = body;
  }
  answer(status: number, body: string) {
    this.status = status;
    this.responseText = body;
    this.onload?.();
  }
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  useOrgStore.setState({ activeOrgId: null });
});

function start(organizationId: string | null = "org-1") {
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  const onPercent = vi.fn();
  const form = new FormData();
  const done = postWithProgress("/projects/p-1/files", form, {
    organizationId,
    onPercent,
    failed: "Upload failed",
  });
  return { xhr: FakeXhr.last!, onPercent, form, done };
}

describe("postWithProgress", () => {
  it("posts through the BFF in the organization, reporting how much has gone", async () => {
    const { xhr, onPercent, form, done } = start();

    expect(xhr.opened).toEqual(["POST", "/api/projects/p-1/files"]);
    expect(new Headers(xhr.headers).get("X-Organization-Id")).toBe("org-1");
    expect(xhr.sent).toBe(form);
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 4 } as ProgressEvent);
    xhr.upload.onprogress?.({ lengthComputable: false, loaded: 0, total: 0 } as ProgressEvent);
    xhr.upload.onload?.();
    xhr.answer(201, JSON.stringify({ path: "a.md" }));

    await expect(done).resolves.toEqual({ path: "a.md" });
    expect(onPercent.mock.calls).toEqual([[25], [null], [100]]);
  });

  it("sends no organization header outside one, and takes an empty answer", async () => {
    useOrgStore.setState({ activeOrgId: "another-org" });
    const { xhr, done } = start(null);
    expect(new Headers(xhr.headers).has("X-Organization-Id")).toBe(false);
    xhr.answer(204, "");
    await expect(done).resolves.toBeNull();
  });

  it("rejects with the server's own message, or the fallback where there is none", async () => {
    const refused = start();
    refused.xhr.answer(413, JSON.stringify({ error: { message: "Too large" } }));
    await expect(refused.done).rejects.toEqual(expect.objectContaining({ message: "Too large" }));

    const offline = start();
    offline.xhr.onerror?.();
    const error = await offline.done.catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toBe("Upload failed");
  });
});

describe("multipart uploads across session expiry", () => {
  const part = 8 * 1024 ** 2;
  const size = 3 * 1024 ** 3;
  const progress = () => ({ organizationId: "org-1", onPercent: vi.fn(), failed: "Failed" });

  function archive() {
    const file = new File([], "archive.zip");
    Object.defineProperty(file, "size", { value: size });
    vi.spyOn(file, "slice").mockImplementation(() => new Blob(["sample"]));
    return file;
  }

  it.each([
    ["/projects/p/files/parts", 270 * part],
    ["/conversations/c/workspace/parts", size - part],
  ] as const)("replays only the refused part of %s after one refresh", async (path, expiresAt) => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const refresh = vi.fn().mockResolvedValue(Response.json({ access_token: "fresh" }));
    vi.stubGlobal("fetch", refresh);
    useOrgStore.setState({ activeOrgId: "another-org" });
    const options = progress();
    const file = archive();
    let received = 0;
    let refused: FormData | undefined;
    const ids = new Set<FormDataEntryValue | null>();
    const sent = vi.spyOn(FakeXhr.prototype, "send").mockImplementation(function (
      this: FakeXhr,
      body,
    ) {
      if (!(body instanceof FormData)) throw new Error("Missing multipart form");
      expect(body.has("cancel")).toBe(false);
      expect(this.opened).toEqual(["POST", "/api" + path]);
      expect(new Headers(this.headers).get("X-Organization-Id")).toBe("org-1");
      expect(body.get("offset")).toBe(String(received));
      ids.add(body.get("upload_id"));
      this.upload.onload?.();
      expect(options.onPercent).not.toHaveBeenCalledWith(100);
      if (received === expiresAt) {
        if (!refused) {
          refused = body;
          this.answer(401, '{"code":"NOT_AUTHENTICATED"}');
          return;
        }
        expect(body).toBe(refused);
      }
      received += part;
      this.answer(200, JSON.stringify({ received, path: file.name }));
    });
    await expect(uploadWorkspaceFile(path, file, file.name, options)).resolves.toBe(file.name);
    expect(refresh).toHaveBeenCalledExactlyOnceWith("/api/auth/refresh", expect.any(Object));
    expect(sent).toHaveBeenCalledTimes(385);
    expect(ids.size).toBe(1);
    expect(received).toBe(size);
    expect(options.onPercent.mock.calls.flat()).toEqual(
      Array.from({ length: 101 }, (_, index) => index),
    );
  });

  it("stops without another part or a cancellation under a replacement session", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const refresh = vi.fn().mockImplementation(() => {
      useAuthStore.getState().invalidateSessionWork();
      return Promise.resolve(Response.json({}));
    });
    vi.stubGlobal("fetch", refresh);
    const sent = vi.spyOn(FakeXhr.prototype, "send").mockImplementation(function (this: FakeXhr) {
      this.answer(401, '{"code":"NOT_AUTHENTICATED"}');
    });
    const options = progress();
    await expect(
      uploadWorkspaceFile("/parts", archive(), "archive.zip", options),
    ).rejects.toBeInstanceOf(SessionChangedError);
    expect(sent).toHaveBeenCalledTimes(1);
    expect(options.onPercent).not.toHaveBeenCalledWith(100);
  });
});
