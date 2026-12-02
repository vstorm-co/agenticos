import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, renderHook, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { apiClient } from "@/lib/api-client";
import type { AgentCard } from "@/lib/agent-card-api";
import { qk } from "@/lib/query-keys";
import { useEvalTarget } from "./eval-target";
import { StartEvalFields, TargetChoice } from "./start-eval-fields";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));

const card: AgentCard = {
  id: "agent-1",
  slug: "support",
  name: "Support",
  description: null,
  kind: "agent",
  status: "published",
  current_version_id: "version-7",
  current_version: 7,
  can_run: true,
  can_edit: false,
  can_publish: false,
  can_view_configuration: false,
  has_avatar: false,
  avatar_color: null,
  categories: [],
  tags: [],
  starters: [],
};
function wrapper(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}
function PublishedEvaluation() {
  const target = useEvalTarget(card.id);
  return (
    <>
      <TargetChoice
        targets={target.targets}
        value={target.preferred}
        currentVersion={target.currentVersion}
        draftDiffers={target.draftDiffers}
        onChange={vi.fn()}
      />
      <StartEvalFields
        agentId={card.id}
        canViewConfiguration={target.canViewConfiguration}
        datasets={[]}
        datasetId=""
        request={{
          dataset_id: "",
          candidate: "version",
          paired_baseline: false,
          model_profile_ids: [],
          from_recordings: false,
          live_reads: false,
        }}
        onChange={vi.fn()}
        onOpenCases={vi.fn()}
      />
    </>
  );
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockImplementation(async (url) => {
    if (url === `/agents/${card.id}/card`) return card;
    throw new Error(`Forbidden configuration request: ${url}`);
  });
});

describe("evaluation targets without configuration authority", () => {
  it("offers the public published version without fetching specs or environments", async () => {
    render(<PublishedEvaluation />, { wrapper: wrapper() });
    expect(await screen.findByRole("radio", { name: /v7 alone/ })).toBeChecked();
    expect(screen.queryByRole("radio", { name: /The draft/ })).not.toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("does not infer stored draft access from an edit flag without configuration access", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, can_edit: true });
    const { result } = renderHook(() => useEvalTarget(card.id), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.preferred).toBe("version"));
    expect(result.current.targets).toEqual(["version"]);
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("ignores old cached private specs after configuration access was revoked", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(qk.agents.detail(card.id), {
      draft_spec: { instructions: "PRIVATE DRAFT" },
      can_edit: true,
    });
    client.setQueryData(qk.agents.version(card.id, "version-7"), {
      version: 7,
      spec: { instructions: "PRIVATE LIVE" },
    });
    const { result } = renderHook(() => useEvalTarget(card.id), { wrapper: wrapper(client) });
    await waitFor(() => expect(result.current.preferred).toBe("version"));
    expect(result.current.targets).toEqual(["version"]);
    expect(result.current.draftDiffers).toBe(false);
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("does not fetch configuration while the public card is pending", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useEvalTarget(card.id), { wrapper: wrapper() });
    expect(result.current.preferred).toBeNull();
    expect(result.current.isLoading).toBe(true);
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("does not request even a public card until an agent is selected", () => {
    const { result } = renderHook(() => useEvalTarget(null), { wrapper: wrapper() });
    expect(result.current.targets).toEqual([]);
    expect(result.current.preferred).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("keeps draft-only evaluation for an authorized editor of an unpublished agent", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url) => {
      if (url.endsWith("/card"))
        return {
          ...card,
          current_version_id: null,
          current_version: null,
          can_edit: true,
          can_view_configuration: true,
        };
      if (url === `/agents/${card.id}`) return { draft_spec: { instructions: "Draft" } };
      throw new Error(`Unexpected request: ${url}`);
    });
    const { result } = renderHook(() => useEvalTarget(card.id), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.preferred).toBe("draft"));
    expect(result.current.targets).toEqual(["draft"]);
    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("compares private specs only for a caller authorized to read and edit them", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url) => {
      if (url.endsWith("/card")) return { ...card, can_edit: true, can_view_configuration: true };
      if (url === `/agents/${card.id}`) return { draft_spec: { instructions: "Updated" } };
      if (url === `/agents/${card.id}/versions/version-7`)
        return { version: 7, spec: { instructions: "Live" } };
      throw new Error(`Unexpected request: ${url}`);
    });
    const { result } = renderHook(() => useEvalTarget(card.id), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.preferred).toBe("compare"));
    expect(result.current.targets).toEqual(["compare", "version"]);
    expect(result.current.draftDiffers).toBe(true);
    expect(apiClient.get).toHaveBeenCalledTimes(3);
  });
});
