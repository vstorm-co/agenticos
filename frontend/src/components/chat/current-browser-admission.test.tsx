import { NextIntlClientProvider } from "next-intl";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api-client";
import type { ConversationEnvironment } from "@/lib/conversation-environments-api";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { ChatScope } from "@/stores/chat-scope";
import { CurrentBrowserAdmissionProvider } from "./current-browser-admission";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { TurnBrowses } from "./browser-card";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));
const agent = "11111111-1111-4111-8111-111111111111";
const browser: ConversationEnvironment = {
  id: "33333333-3333-4333-8333-333333333333",
  agent_id: agent,
  kind: "browser",
  execution_target: "agent",
  state: "ready",
  control: "none",
  can_control: true,
  expires_at: null,
  refusal: null,
  session_lifetime: "conversation",
  idle_seconds: 900,
};
function View() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <output data-testid="panel">{workspace.environment ?? "closed"}</output>
      <TurnBrowses
        calls={[
          {
            id: "durable-call",
            name: "browser_open",
            args: { url: "https://example.test" },
            status: "completed",
            result: "PAGE: Wikipedia - https://www.wikipedia.org/\nSCROLL: more below",
          },
        ]}
      />
    </>
  );
}
function tree(client: QueryClient, conversation = "chat-one", allowed = true) {
  return (
    <NextIntlClientProvider locale="en" messages={{}}>
      <QueryClientProvider client={client}>
        <ChatScope agentId={agent}>
          <ChatWorkspaceProvider
            shared
            conversationId={conversation}
            environmentPanels={allowed ? ["browser"] : []}
          >
            <CurrentBrowserAdmissionProvider
              conversationId={conversation}
              agentId={allowed ? agent : null}
            >
              <View />
            </CurrentBrowserAdmissionProvider>
          </ChatWorkspaceProvider>
        </ChatScope>
      </QueryClientProvider>
    </NextIntlClientProvider>
  );
}
beforeEach(() => {
  vi.resetAllMocks();
  useAuthStore.setState({
    sessionOwnerId: "owner",
    user: { id: "actor", email: "reader@example.com", is_active: true, created_at: "2026-01-01" },
  });
  useOrgStore.setState({ activeOrgId: "org" });
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [browser, { ...browser, kind: "desktop", state: "not_started" }],
  });
});
it("restores a durable PAGE entry through the exact passive admission and opens the current browser", async () => {
  render(tree(new QueryClient()));
  await userEvent.click(await screen.findByRole("button", { name: "Open current browser" }));
  expect(screen.getByTestId("panel")).toHaveTextContent("browser");
  expect(apiClient.get).toHaveBeenCalledWith(
    `/conversations/chat-one/environments?agent_id=${agent}&project_execution_target=agent`,
  );
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(apiClient.delete).not.toHaveBeenCalled();
});
it("does not expose cached ownership when controls lose access", async () => {
  const client = new QueryClient();
  const view = render(tree(client));
  await screen.findByRole("button", { name: "Open current browser" });
  view.rerender(tree(client, "chat-one", false));
  expect(screen.queryByRole("button", { name: "Open current browser" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Visit site: Wikipedia" })).toHaveAttribute(
    "href",
    "https://www.wikipedia.org/",
  );
});
it("never reuses another conversation admission during a pending read", async () => {
  const client = new QueryClient();
  const view = render(tree(client));
  await screen.findByRole("button", { name: "Open current browser" });
  vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
  view.rerender(tree(client, "chat-two"));
  expect(screen.queryByRole("button", { name: "Open current browser" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Visit site: Wikipedia" })).toBeInTheDocument();
});
it.each(["expired", "not_started", "starting", "failed"] as const)(
  "keeps the external visit for a %s admission",
  async (state) => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        { ...browser, state },
        { ...browser, kind: "desktop", state: "not_started" },
      ],
    });
    const client = new QueryClient();
    render(tree(client));
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(screen.queryByRole("button", { name: "Open current browser" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Visit site: Wikipedia" })).toBeInTheDocument();
  },
);
it("does not promote a refused or expired ready resource", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [
      {
        ...browser,
        expires_at: "2000-01-01T00:00:00Z",
        refusal: { code: "environment_changed", message: "Changed" },
      },
      { ...browser, kind: "desktop", state: "not_started" },
    ],
  });
  const client = new QueryClient();
  render(tree(client));
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(screen.queryByRole("button", { name: "Open current browser" })).not.toBeInTheDocument();
});
it("keeps historical visits when admission reading is denied", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new Error("denied"));
  const client = new QueryClient();
  render(tree(client));
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(screen.getByRole("link", { name: "Visit site: Wikipedia" })).toBeInTheDocument();
});
