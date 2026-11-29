import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";

const api = vi.hoisted(() => ({ mcpAppCallTool: vi.fn(), mcpAppApprovalStatus: vi.fn() }));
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
        await vi.advanceTimersByTimeAsync(2100);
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

  it("passes ordinary failures through without creating an approval", async () => {
    const error = new ApiError(403, "Refused");
    api.mcpAppCallTool.mockRejectedValueOnce(error);
    const { result } = renderHook(() => useMcpAppRelay("conv", "msg", "call"));
    await expect(result.current.callTool("write", {})).rejects.toBe(error);
    expect(result.current.pending).toEqual([]);
    expect(api.mcpAppApprovalStatus).not.toHaveBeenCalled();
  });
});
