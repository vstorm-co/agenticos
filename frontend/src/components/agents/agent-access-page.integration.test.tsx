import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useAgentSelectionStore } from "@/stores/agent-selection-store";
import type { AgentCard } from "@/types/agents";
import { AgentAccessPage } from "./agent-access-page";

const { push, builderMounted } = vi.hoisted(() => ({ push: vi.fn(), builderMounted: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/hooks/use-organizations", () => ({ useOrganizationList: () => ({ data: [] }) }));

const card: AgentCard = {
  id: "agent-1",
  slug: "support",
  name: "Support",
  description: "Answers customer questions",
  kind: "agent",
  current_version_id: "version-1",
  current_version: 1,
  can_edit: false,
  can_publish: false,
  status: "published",
  has_avatar: false,
  avatar_color: null,
  categories: [],
  tags: [],
  can_run: true,
  can_view_configuration: false,
  starters: [],
};
function Builder() {
  builderMounted();
  return <div>Private instructions editor</div>;
}
function mount(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <AgentAccessPage agentId={card.id}>
        <Builder />
      </AgentAccessPage>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockResolvedValue(card);
  useAgentSelectionStore.getState().select(null);
});

describe("agent discovery and configuration access", () => {
  it("shows a public profile without mounting or requesting the Builder", async () => {
    mount();
    expect(await screen.findByRole("heading", { name: "Support" })).toBeVisible();
    expect(screen.getByText(card.description!)).toBeVisible();
    expect(builderMounted).not.toHaveBeenCalled();
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith("/agents/agent-1/card");
    await userEvent.click(screen.getByRole("button", { name: "Open in chat" }));
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe(card.id);
    expect(push).toHaveBeenCalledWith("/chat");
  });

  it("mounts the configuration only after the server permits it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, can_view_configuration: true });
    mount();
    expect(await screen.findByText("Private instructions editor")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open in chat" })).not.toBeInTheDocument();
  });

  it("keeps configuration unmounted while discovery is pending", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    mount();
    expect(builderMounted).not.toHaveBeenCalled();
    expect(screen.queryByText("Private instructions editor")).not.toBeInTheDocument();
  });

  it("does not offer chat without run permission", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, can_run: false });
    mount();
    expect(await screen.findByRole("heading", { name: "Support" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open in chat" })).not.toBeInTheDocument();
  });

  it("does not offer ordinary chat for a system agent used by evaluations", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, kind: "judge", can_run: true });
    mount();
    expect(await screen.findByRole("heading", { name: "Support" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open in chat" })).not.toBeInTheDocument();
  });

  it("does not offer chat for an unpublished agent", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, status: "draft" });
    mount();
    expect(await screen.findByRole("heading", { name: "Support" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open in chat" })).not.toBeInTheDocument();
  });

  it.each([403, 404])("hides a stale authorized card after a %i refusal", async (status) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(qk.agents.card(card.id, null, null), {
      ...card,
      can_view_configuration: true,
    });
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(status, "Unavailable"));
    mount(client);
    expect(await screen.findByRole("link", { name: "Back" })).toBeVisible();
    expect(screen.queryByText("Private instructions editor")).not.toBeInTheDocument();
  });

  it("refuses a malformed configuration authority flag", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, can_view_configuration: "true" });
    mount();
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(builderMounted).not.toHaveBeenCalled();
  });

  it("offers a retry for a failed read without showing a false empty profile", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("Unavailable"));
    mount();
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(builderMounted).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Support" })).toBeVisible());
  });
});
