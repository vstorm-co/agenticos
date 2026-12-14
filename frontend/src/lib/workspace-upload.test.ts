import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores";
import { ApiError, SessionChangedError } from "./api-error";
import { uploadProjectFile } from "./projects-api";
import { postWithProgress } from "./upload-with-progress";
import { uploadWorkspaceFile } from "./workspace-upload";

vi.mock("./upload-with-progress", () => ({ postWithProgress: vi.fn() }));

const partBytes = 8 * 1024 ** 2;
const size = 3 * 1024 ** 3;
const post = vi.mocked(postWithProgress);

function source() {
  const file = new File([], "source.bin");
  Object.defineProperty(file, "size", { value: size });
  vi.spyOn(file, "slice").mockImplementation(() => new Blob(["sample"]));
  return file;
}
const options = { organizationId: "tenant", failed: "failed", onPercent: vi.fn() };
beforeEach(() => {
  post.mockReset();
  options.onPercent.mockClear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("large workspace transfers", () => {
  it("slices a 3 GiB project file sequentially, with one upload id and progress until publication", async () => {
    const file = source();
    let received = 0;
    let active = false;
    const ids = new Set<FormDataEntryValue | null>();
    post.mockImplementation(async (endpoint, body, progress) => {
      expect(active).toBe(false);
      active = true;
      expect(endpoint).toBe("/projects/p/files/parts");
      expect(body.get("path")).toBe("data/source.bin");
      expect(body.get("offset")).toBe(String(received));
      expect(body.get("size")).toBe(String(size));
      expect(progress.organizationId).toBe("tenant");
      ids.add(body.get("upload_id"));
      progress.onPercent(null);
      progress.onPercent(100);
      expect(options.onPercent).not.toHaveBeenCalledWith(100);
      await Promise.resolve();
      received += partBytes;
      active = false;
      return { path: "data/source.bin", received };
    });
    await uploadProjectFile("p", file, "data/source.bin", options);
    expect(ids.size).toBe(1);
    expect(file.slice).toHaveBeenCalledTimes(384);
    expect(file.slice).toHaveBeenNthCalledWith(1, 0, partBytes);
    expect(file.slice).toHaveBeenLastCalledWith(size - partBytes, size);
    expect(options.onPercent.mock.calls.flat()).toEqual(
      Array.from({ length: 101 }, (_, index) => index),
    );
  });

  it("replays the same part at 8% of a 3 GiB upload after a 500 and a lost acknowledgement", async () => {
    vi.useFakeTimers();
    const file = source();
    const offset = 31 * partBytes;
    const attempts: FormData[] = [];
    let received = 0;
    post.mockImplementation(async (_endpoint, body, progress) => {
      expect(body.has("cancel")).toBe(false);
      expect(progress.organizationId).toBe("tenant");
      const start = Number(body.get("offset"));
      progress.onPercent(100);
      if (start === offset) {
        attempts.push(body);
        if (attempts.length === 1) throw new ApiError(500, "server error");
        if (attempts.length === 2) {
          received += partBytes;
          throw new ApiError(0, "offline");
        }
        expect(received).toBe(start + partBytes);
      } else {
        expect(start).toBe(received);
        received += partBytes;
      }
      return { path: "data/source.bin", received };
    });
    const done = uploadProjectFile("p", file, "data/source.bin", options);
    await vi.runAllTimersAsync();
    await done;
    expect(attempts).toHaveLength(3);
    expect(attempts.every((body) => body === attempts[0])).toBe(true);
    expect(new Set(post.mock.calls.map(([, body]) => body.get("upload_id"))).size).toBe(1);
    expect(file.slice).toHaveBeenCalledTimes(384);
    expect(received).toBe(size);
    expect(options.onPercent.mock.calls.flat()).toEqual(
      Array.from({ length: 101 }, (_, index) => index),
    );
  });

  it("honours Retry-After, bounds retries and cancels once on a persistent server failure", async () => {
    vi.useFakeTimers();
    const failure = new ApiError(503, "busy", undefined, "2");
    post.mockRejectedValue(failure);
    const failed = expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toBe(
      failure,
    );
    await vi.advanceTimersByTimeAsync(1999);
    expect(post).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(post).toHaveBeenCalledTimes(2);
    await vi.runAllTimersAsync();
    await failed;
    expect(post.mock.calls.map(([, body]) => body.has("cancel"))).toEqual([
      false,
      false,
      false,
      false,
      true,
    ]);
    expect(options.onPercent).not.toHaveBeenCalledWith(100);
  });

  it("cancels instead of retrying before a long Retry-After expires", async () => {
    const failure = new ApiError(503, "busy", undefined, "120");
    post.mockRejectedValue(failure);
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toBe(failure);
    expect(post.mock.calls.map(([, body]) => body.has("cancel"))).toEqual([false, true]);
  });

  it("never replays a possibly published final part", async () => {
    const failure = new ApiError(500, "unknown outcome");
    post.mockImplementation(async (_endpoint, body) => {
      const received = Number(body.get("offset")) + partBytes;
      if (received === size) throw failure;
      return { path: "a", received };
    });
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toBe(failure);
    expect(post).toHaveBeenCalledTimes(385);
    expect(post.mock.calls.at(-1)?.[1].get("cancel")).toBe("true");
    expect(options.onPercent).not.toHaveBeenCalledWith(100);
  });

  it("stops without retry or cleanup if the login changes during backoff", async () => {
    vi.useFakeTimers();
    post.mockRejectedValueOnce(new ApiError(500, "server error"));
    const failed = expect(
      uploadWorkspaceFile("/chat", source(), "a", options),
    ).rejects.toBeInstanceOf(SessionChangedError);
    await vi.advanceTimersByTimeAsync(1);
    useAuthStore.getState().invalidateSessionWork();
    await vi.runAllTimersAsync();
    await failed;
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("replays a lost part once and cancels staging on a bad acknowledgement", async () => {
    post
      .mockRejectedValueOnce(new ApiError(503, "offline"))
      .mockResolvedValueOnce({ path: "uploads/a", received: partBytes })
      .mockResolvedValueOnce({ path: "uploads/a", received: 1 })
      .mockImplementationOnce(async (_endpoint, _body, progress) => {
        progress.onPercent(100);
        return {};
      });
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toThrow("failed");
    expect(post.mock.calls.map(([, body]) => body.get("offset"))).toEqual([
      "0",
      "0",
      String(partBytes),
      String(partBytes),
    ]);
    expect(post.mock.calls.at(-1)?.[1].get("cancel")).toBe("true");
    expect(options.onPercent).not.toHaveBeenCalledWith(100);
  });

  it("does not continue the next part under a different login", async () => {
    post.mockImplementationOnce(async () => {
      useAuthStore.getState().invalidateSessionWork();
      return { path: "uploads/a", received: partBytes };
    });
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toBeInstanceOf(
      SessionChangedError,
    );
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("does not start another refresh through cleanup after a refused session", async () => {
    const refusal = new ApiError(401, "Session expired");
    post.mockRejectedValueOnce(refusal);
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toBe(refusal);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("preserves a quota refusal when cleanup also fails", async () => {
    post
      .mockRejectedValueOnce(new ApiError(400, "quota"))
      .mockRejectedValueOnce(new Error("offline"));
    await expect(uploadWorkspaceFile("/chat", source(), "a", options)).rejects.toThrow("quota");
    expect(post).toHaveBeenCalledTimes(2);
  });
});
