import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";

const api = vi.hoisted(() => ({
  mcpAppCallTool: vi.fn(),
  mcpAppApprovalStatus: vi.fn(),
  mcpAppReadResource: vi.fn(),
}));
vi.mock("@/lib/mcp-apps-api", () => api);
import { useMcpAppRelay } from "./use-mcp-app-relay";

function needsApproval(canDecide = true, id = "approval-1", account: unknown = "Shared charts") {
  return new ApiError(409, "Approval required", {
    error: {
      code: "APPROVAL_REQUIRED",
      message: "Approval required",
      details: { approval_required: true, approval_id: id, account, can_decide: canDecide },
    },
  });
}

beforeEach(() => vi.resetAllMocks());

describe("useMcpAppRelay", () => {
  it("keeps the RPC pending until approved, then submits the original call once with its approval", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.mcpAppCallTool
        .mockRejectedValueOnce(needsApproval())
        .mockResolvedValueOnce({ content: [] });
      api.mcpAppApprovalStatus
        .mockResolvedValueOnce({ status: "pending", can_decide: false })
        .mockResolvedValueOnce({ status: "approved", can_decide: false });
      const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
      let reply: Promise<unknown>;
      act(() => {
        reply = result.current.callTool("write", { value: 3 });
      });
      await waitFor(() =>
        expect(result.current.pending).toMatchObject([
          { id: "approval-1", may_decide: false, account: "Shared charts" },
        ]),
      );
      expect(api.mcpAppCallTool).toHaveBeenCalledTimes(1);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      await expect(reply!).resolves.toEqual({ content: [] });
      expect(api.mcpAppCallTool).toHaveBeenLastCalledWith(
        "conv",
        "msg",
        "call",
        "write",
        { value: 3 },
        "approval-1",
      );
      expect(result.current.pending).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each(["rejected", "expired"])(
    "returns a %s decision to the page without calling the tool",
    async (status) => {
      api.mcpAppCallTool.mockRejectedValueOnce(needsApproval(true, "approval-1", null));
      api.mcpAppApprovalStatus.mockResolvedValue({ status, can_decide: true });
      const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
      await act(async () => {
        await expect(result.current.callTool("write", {})).rejects.toMatchObject({ status: 403 });
      });
      expect(api.mcpAppCallTool).toHaveBeenCalledTimes(1);
      expect(result.current.pending).toEqual([]);
    },
  );

  it("does not resume a page request after its frame was removed", async () => {
    api.mcpAppCallTool.mockRejectedValueOnce(needsApproval());
    let release!: (state: { status: string; can_decide: boolean }) => void;
    api.mcpAppApprovalStatus.mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }),
    );
    const { result, unmount } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    let reply!: Promise<unknown>;
    act(() => {
      reply = result.current.callTool("write", {});
    });
    const rejected = expect(reply).rejects.toMatchObject({ name: "AbortError" });
    await waitFor(() => expect(api.mcpAppApprovalStatus).toHaveBeenCalledTimes(1));
    unmount();
    release({ status: "approved", can_decide: true });
    await rejected;
    expect(api.mcpAppCallTool).toHaveBeenCalledTimes(1);
  });

  it("cancels concurrent pending requests while their polling timers are waiting", async () => {
    api.mcpAppCallTool
      .mockRejectedValueOnce(needsApproval(true, "a1"))
      .mockRejectedValueOnce(needsApproval(true, "a2"));
    api.mcpAppApprovalStatus.mockResolvedValue({ status: "pending", can_decide: true });
    const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    let first!: Promise<unknown>;
    let second!: Promise<unknown>;
    act(() => {
      first = result.current.callTool("write", { value: 1 });
      second = result.current.callTool("write", { value: 2 });
    });
    const firstCancelled = expect(first).rejects.toMatchObject({ name: "AbortError" });
    const secondCancelled = expect(second).rejects.toMatchObject({ name: "AbortError" });
    await waitFor(() => expect(result.current.pending).toHaveLength(2));
    await act(async () => {
      result.current.cancel();
    });
    await Promise.all([firstCancelled, secondCancelled]);
    expect(result.current.pending).toEqual([]);
    expect(api.mcpAppCallTool).toHaveBeenCalledTimes(2);
  });

  it("rejects a fifth in-flight tool request before sending it and reuses completed slots", async () => {
    const held = Promise.withResolvers<Record<string, unknown>>();
    api.mcpAppCallTool.mockReturnValue(held.promise);
    const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    const active = Array.from({ length: 4 }, (_, i) => result.current.callTool("read", { i }));
    await expect(result.current.callTool("write", {})).rejects.toMatchObject({ status: 429 });
    expect(api.mcpAppCallTool).toHaveBeenCalledTimes(4);
    await act(async () => {
      held.resolve({ content: [] });
      await Promise.all(active);
    });
    api.mcpAppCallTool.mockResolvedValue({ content: [] });
    await expect(result.current.callTool("read", {})).resolves.toEqual({ content: [] });
    expect(api.mcpAppCallTool).toHaveBeenCalledTimes(5);
  });

  it("bounds waiting approvals to four pollers, with five seconds between reads", async () => {
    vi.useFakeTimers();
    try {
      api.mcpAppCallTool.mockRejectedValue(needsApproval());
      api.mcpAppApprovalStatus.mockResolvedValue({ status: "pending", can_decide: true });
      const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
      let active: Promise<unknown>[] = [];
      await act(async () => {
        active = Array.from({ length: 4 }, (_, i) => result.current.callTool("write", { i }));
      });
      expect(api.mcpAppApprovalStatus).toHaveBeenCalledTimes(4);
      await expect(result.current.callTool("write", {})).rejects.toMatchObject({ status: 429 });
      expect(api.mcpAppCallTool).toHaveBeenCalledTimes(4);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4999);
      });
      expect(api.mcpAppApprovalStatus).toHaveBeenCalledTimes(4);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      expect(api.mcpAppApprovalStatus).toHaveBeenCalledTimes(8);
      const cancelled = active.map((request) =>
        expect(request).rejects.toMatchObject({ name: "AbortError" }),
      );
      await act(async () => result.current.cancel());
      await Promise.all(cancelled);
      expect(result.current.pending).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shares admission between resources and tools and releases a failed read's slot", async () => {
    const resource = Promise.withResolvers<Record<string, unknown>>();
    const tool = Promise.withResolvers<Record<string, unknown>>();
    api.mcpAppReadResource.mockReturnValue(resource.promise);
    api.mcpAppCallTool.mockReturnValue(tool.promise);
    const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    const reads = [result.current.readResource("ui://a"), result.current.readResource("ui://b")];
    const tools = [result.current.callTool("read", {}), result.current.callTool("read", {})];
    const failed = reads.map((read) => expect(read).rejects.toThrow("Unavailable"));
    await expect(result.current.readResource("ui://c")).rejects.toMatchObject({ status: 429 });
    await expect(result.current.callTool("read", {})).rejects.toMatchObject({ status: 429 });
    expect(api.mcpAppReadResource).toHaveBeenCalledTimes(2);
    expect(api.mcpAppCallTool).toHaveBeenCalledTimes(2);
    resource.reject(new Error("Unavailable"));
    await Promise.all(failed);
    api.mcpAppReadResource.mockResolvedValue({ contents: [] });
    await expect(result.current.readResource("ui://c")).resolves.toEqual({ contents: [] });
    tool.resolve({ content: [] });
    await Promise.all(tools);
  });

  it("cancels a resource read when its frame leaves and drops a late result", async () => {
    const held = Promise.withResolvers<Record<string, unknown>>();
    api.mcpAppReadResource.mockReturnValue(held.promise);
    const { result, unmount } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    const read = result.current.readResource("ui://private");
    const cancelled = expect(read).rejects.toMatchObject({ name: "AbortError" });
    unmount();
    expect(api.mcpAppReadResource.mock.calls[0]?.[4]).toMatchObject({ aborted: true });
    held.resolve({ contents: [{ text: "private result" }] });
    await cancelled;
  });

  it("passes ordinary failures through without creating an approval", async () => {
    const error = new ApiError(403, "Refused");
    api.mcpAppCallTool.mockRejectedValueOnce(error);
    const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    await expect(result.current.callTool("write", {})).rejects.toBe(error);
    expect(result.current.pending).toEqual([]);
    expect(api.mcpAppApprovalStatus).not.toHaveBeenCalled();
  });
});
