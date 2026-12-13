import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const push = vi.hoisted(() => vi.fn());
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push }) }));

import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";
import { useAskAgenticOS } from "./use-ask-agenticos";

describe("useAskAgenticOS", () => {
  it("writes the words for AgenticOS and opens a new chat with it, one per ask", () => {
    const { result } = renderHook(() => useAskAgenticOS());

    result.current("Make an agent of this");
    const first = useAgenticOSAskStore.getState().request;
    expect(first?.text).toBe("Make an agent of this");
    expect(push).toHaveBeenLastCalledWith(`/chat?new=ask-${first?.id}&answerer=agenticos`);

    result.current();
    const second = useAgenticOSAskStore.getState().request;
    expect(second?.text).toBe("");
    expect(second?.id).not.toBe(first?.id);
    expect(push).toHaveBeenLastCalledWith(`/chat?new=ask-${second?.id}&answerer=agenticos`);
  });
});
