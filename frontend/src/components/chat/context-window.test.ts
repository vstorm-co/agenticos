import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { contextWindowDenominator, useContextWindow } from "./context-window";

const state = vi.hoisted(() => ({
  profiles: [] as { id: string; context_length?: number | null }[],
  agents: [] as { id: string; context_window_tokens?: number | null }[],
  selectedAgentId: null as string | null,
}));

vi.mock("@/hooks/use-model-providers", () => ({
  useModelProviders: () => ({ profiles: state.profiles }),
}));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({ agents: state.agents }),
}));
vi.mock("@/stores/agent-selection-store", () => ({
  useAgentSelectionStore: (select: (value: { selectedAgentId: string | null }) => string | null) =>
    select({ selectedAgentId: state.selectedAgentId }),
}));

beforeEach(() => {
  state.profiles = [];
  state.agents = [];
  state.selectedAgentId = null;
});

describe("contextWindowDenominator", () => {
  it("divides by the agent's window when that ceiling is tighter than the picked model", () => {
    // Long conversations set to 200k, a saved pick whose model accepts 1M.
    // The ring used to measure the model's full length and stay near empty
    // while compaction already fired at 180k.
    expect(contextWindowDenominator(200_000, true, 1_000_000)).toBe(200_000);
  });

  it("divides by the picked model when that model accepts less than the agent allows", () => {
    expect(contextWindowDenominator(200_000, true, 128_000)).toBe(128_000);
    expect(contextWindowDenominator(200_000, true, 200_000)).toBe(200_000);
  });

  it("keeps the agent's window when nobody has picked a model", () => {
    expect(contextWindowDenominator(200_000, false, null)).toBe(200_000);
  });

  it("uses the picked model's window when the agent lists none", () => {
    expect(contextWindowDenominator(null, true, 1_000_000)).toBe(1_000_000);
  });

  it("draws no share when a picked profile recorded no window", () => {
    expect(contextWindowDenominator(200_000, true, null)).toBeNull();
  });

  it("draws no share when neither the agent nor a pick can say", () => {
    expect(contextWindowDenominator(null, false, null)).toBeNull();
    expect(contextWindowDenominator(null, true, null)).toBeNull();
  });
});

describe("useContextWindow", () => {
  it("divides by the selected agent's listed window when that is tighter than the pick", () => {
    state.selectedAgentId = "everyday";
    state.agents = [
      { id: "other", context_window_tokens: 1_000_000 },
      { id: "everyday", context_window_tokens: 200_000 },
    ];
    state.profiles = [
      { id: "ignored", context_length: 8_192 },
      { id: "picked", context_length: 1_000_000 },
    ];
    const { result } = renderHook(() => useContextWindow("picked"));
    expect(result.current).toBe(200_000);
  });

  it("keeps the selected agent's window when no model is picked", () => {
    state.selectedAgentId = "everyday";
    state.agents = [{ id: "everyday", context_window_tokens: 200_000 }];
    state.profiles = [{ id: "picked", context_length: 1_000_000 }];
    const { result } = renderHook(() => useContextWindow(null));
    expect(result.current).toBe(200_000);
  });
});
