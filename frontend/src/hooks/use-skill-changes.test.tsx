import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useSkillChangeScan,
  useSkillChanges,
  useSkillProposalsAwaiting,
} from "./use-skill-changes";
import { qk } from "@/lib/query-keys";
import * as api from "@/lib/skill-changes-api";
import type { SkillChangeRecord } from "@/lib/skill-changes-api";
import type { ArtifactScan } from "@/types/artifact-scan";

vi.mock("@/lib/skill-changes-api", () => ({
  listSkillChanges: vi.fn(),
  applySkillChange: vi.fn(),
  discardSkillChange: vi.fn(),
  getSkillChange: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function change(overrides: Partial<SkillChangeRecord> = {}): SkillChangeRecord {
  return {
    id: "p-1",
    skill_id: "s-1",
    agent_id: "a-1",
    conversation_id: "c-1",
    name: "refunds",
    description: "How refunds work now.",
    content: "Ask for the receipt.",
    resources: {},
    status: "pending",
    decided_by_user_id: null,
    decided_at: null,
    created_at: "2026-08-03T00:00:00Z",
    updated_at: null,
    revision: 1,
    reaches: [],
    reaches_hidden: 0,
    fork_id: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listSkillChanges).mockResolvedValue([change()]);
  vi.mocked(api.applySkillChange).mockResolvedValue(change({ status: "applied" }));
  vi.mocked(api.discardSkillChange).mockResolvedValue(change({ status: "discarded" }));
});

describe("useSkillChanges", () => {
  it("asks for the pending ones by default, because those are the decisions", async () => {
    const { result } = renderHook(() => useSkillChanges(), { wrapper });

    await waitFor(() => expect(result.current.changes).toHaveLength(1));
    expect(api.listSkillChanges).toHaveBeenCalledWith("pending");
  });

  it("accepting refetches, because the skill it rewrote moved too", async () => {
    // A skills page left showing the old body would be showing something no
    // agent is following any more.
    const { result } = renderHook(() => useSkillChanges(), { wrapper });
    await waitFor(() => expect(result.current.changes).toHaveLength(1));

    await act(async () => {
      await result.current.apply(change());
    });

    expect(api.applySkillChange).toHaveBeenCalledWith(change());
    await waitFor(() => expect(api.listSkillChanges).toHaveBeenCalledTimes(2));
  });

  it("refusing refetches too", async () => {
    const { result } = renderHook(() => useSkillChanges(), { wrapper });
    await waitFor(() => expect(result.current.changes).toHaveLength(1));

    await act(async () => {
      await result.current.discard(change());
    });

    expect(api.discardSkillChange).toHaveBeenCalledWith(change());
    await waitFor(() => expect(api.listSkillChanges).toHaveBeenCalledTimes(2));
  });

  it("reports a refused second decision rather than swallowing it", async () => {
    // The server refuses it with a 409; a silent failure here would leave a
    // reviewer believing they had applied something.
    const { toast } = await import("sonner");
    const refused = new Error("This change was already applied.");
    vi.mocked(api.applySkillChange).mockRejectedValue(refused);
    const { result } = renderHook(() => useSkillChanges(), { wrapper });
    await waitFor(() => expect(result.current.changes).toHaveLength(1));

    await expect(
      act(async () => {
        await result.current.apply(change());
      }),
    ).rejects.toThrow(refused);

    expect(toast.error).toHaveBeenCalledWith("This change was already applied.");
    // Read again, so a proposal a newer run rewrote comes back at its new revision.
    await waitFor(() => expect(api.listSkillChanges).toHaveBeenCalledTimes(2));
  });

  it("reports a refusal to discard as well", async () => {
    const { toast } = await import("sonner");
    vi.mocked(api.discardSkillChange).mockRejectedValue(new Error("already discarded"));
    const { result } = renderHook(() => useSkillChanges(), { wrapper });
    await waitFor(() => expect(result.current.changes).toHaveLength(1));

    await expect(
      act(async () => {
        await result.current.discard(change());
      }),
    ).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith("already discarded");
  });

  it("says why the list is empty rather than leaving it looking like nothing pending", async () => {
    vi.mocked(api.listSkillChanges).mockRejectedValue(new Error("403 Forbidden"));
    const { result } = renderHook(() => useSkillChanges(), { wrapper });

    await waitFor(() => expect(result.current.error).toBe("403 Forbidden"));
  });

  it("falls back to a sentence when the failure is not an Error", async () => {
    vi.mocked(api.listSkillChanges).mockRejectedValue("nope");
    const { result } = renderHook(() => useSkillChanges(), { wrapper });

    await waitFor(() => expect(result.current.error).toBe("Failed to load proposed skill changes"));
  });
});

describe("useSkillProposalsAwaiting", () => {
  it("reads the changes nobody decided, and asks nothing of who may not decide them", async () => {
    vi.mocked(api.listSkillChanges).mockResolvedValue([change()]);
    const { result } = renderHook(() => useSkillProposalsAwaiting(), { wrapper });

    await waitFor(() => expect(result.current.changes).toHaveLength(1));
    expect(api.listSkillChanges).toHaveBeenCalledWith("pending");

    vi.mocked(api.listSkillChanges).mockClear();
    const off = renderHook(() => useSkillProposalsAwaiting({ enabled: false }), { wrapper });
    expect(off.result.current.changes).toEqual([]);
    expect(api.listSkillChanges).not.toHaveBeenCalled();
  });
});

it("hides cached proposals from both readers as soon as review access is lost", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { result, rerender } = renderHook(
    (enabled: boolean) => ({
      skills: useSkillChanges("pending", enabled),
      dashboard: useSkillProposalsAwaiting({ enabled }),
    }),
    {
      initialProps: true,
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  );
  await waitFor(() => expect(result.current.skills.changes).toHaveLength(1));
  expect(result.current.dashboard.changes).toHaveLength(1);
  rerender(false);
  expect(result.current.skills.changes).toEqual([]);
  expect(result.current.dashboard.changes).toEqual([]);
  expect(api.listSkillChanges).toHaveBeenCalledTimes(1);
});

it("revalidates a pending proposal cached before another session decided it", async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 60000 } },
  });
  client.setQueryData(qk.skillChanges.list("pending"), [change()]);
  vi.mocked(api.listSkillChanges).mockResolvedValue([]);
  const { result } = renderHook(() => useSkillChanges(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  await waitFor(() => expect(api.listSkillChanges).toHaveBeenCalledWith("pending"));
  await waitFor(() => expect(result.current.changes).toEqual([]));
});

describe("useSkillChangeScan", () => {
  const scan: ArtifactScan = {
    findings: [{ location: "SKILL.md", threat: "html_comment", pattern: "x", excerpt: "<!-- -->" }],
    complete: true,
  };

  it("reads nothing until the change is opened, then its warnings", async () => {
    vi.mocked(api.getSkillChange).mockResolvedValue(change({ scan }));
    const { result, rerender } = renderHook(({ open }) => useSkillChangeScan("p-1", 1, open), {
      wrapper,
      initialProps: { open: false },
    });

    expect(result.current).toBeUndefined();
    expect(api.getSkillChange).not.toHaveBeenCalled();
    rerender({ open: true });

    await waitFor(() => expect(result.current).toEqual(scan));
    expect(api.getSkillChange).toHaveBeenCalledWith("p-1");
  });

  it("reads a rewritten change again rather than show the warnings of its older text", async () => {
    vi.mocked(api.getSkillChange)
      .mockResolvedValueOnce(change({ scan: { findings: [], complete: true } }))
      .mockResolvedValueOnce(change({ revision: 2, scan }));
    const { result, rerender } = renderHook(
      ({ revision }) => useSkillChangeScan("p-1", revision, true),
      { wrapper, initialProps: { revision: 1 } },
    );
    await waitFor(() => expect(result.current).toEqual({ findings: [], complete: true }));

    rerender({ revision: 2 });

    await waitFor(() => expect(result.current).toEqual(scan));
    expect(api.getSkillChange).toHaveBeenCalledTimes(2);
  });
});
