import { beforeEach, describe, expect, it, vi } from "vitest";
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
