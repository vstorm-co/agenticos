import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useChatBandsStore, useOrgStore } from "@/stores";
import { COLLEAGUES, ME } from "@/test-utils/rooms";
import { Perm } from "@/types/permissions";
import { AvailablePeople } from "./available-people";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn() },
}));

const get = vi.mocked(apiClient.get);
let mayRead = true;
let online = true;
let failPresence = false;

beforeEach(() => {
  vi.clearAllMocks();
  mayRead = true;
  online = true;
  failPresence = false;
  useAuthStore.setState({
    user: { id: ME, email: "ada@acme.test", is_active: true, created_at: "2026-01-01T00:00:00Z" },
    sessionOwnerId: ME,
  });
  useChatBandsStore.setState({ folded: [], opened: [] });
  useOrgStore.setState({ activeOrgId: "o-1" });
  get.mockImplementation(async (path) => {
    if (path === "/me/permissions")
      return { permissions: mayRead ? [{ permission: Perm.membersView }] : [] };
    if (path.startsWith("/orgs/o-1/members?"))
      return { items: COLLEAGUES, total: COLLEAGUES.length };
    if (path === "/presence") {
      if (failPresence) throw new Error("offline");
      return {
        items: [
          { user_id: ME, state: "available" },
          { user_id: "u-grace", state: online ? "available" : "offline" },
          { user_id: "u-linus", state: "focus", until: "2026-12-17T15:00:00Z", text: null },
        ],
      };
    }
    if (path === "/people/u-grace")
      return {
        user_id: "u-grace",
        name: "Grace Hopper",
        has_avatar: false,
        avatar_color: null,
        role: "member",
        job_title: null,
        time_zone: null,
        shared_projects: [],
        shared_projects_total: 0,
      };
    throw new Error(path);
  });
});

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AvailablePeople />
    </QueryClientProvider>,
  );
  return client;
}

it("lists other available members, opens their cards and updates when they go offline", async () => {
  const client = mount();
  const region = await screen.findByRole("region", { name: "Available" });
  expect(within(region).getAllByRole("listitem")).toHaveLength(1);
  expect(get).not.toHaveBeenCalledWith("/people/u-grace");
  const user = userEvent.setup();
  await user.click(within(region).getByRole("button", { name: "Show Grace Hopper's card" }));
  expect(await screen.findByRole("heading", { name: "Grace Hopper" })).toBeVisible();
  await user.keyboard("{Escape}");
  const toggle = within(region).getByRole("button", { expanded: true });
  await user.click(toggle);
  expect(within(region).queryByText("Grace Hopper")).toBeNull();
  await user.click(toggle);
  expect(within(region).getByText("Grace Hopper")).toBeVisible();
  online = false;
  await act(async () => {
    await client.invalidateQueries({ queryKey: qk.presence.of("o-1", "u-grace") });
  });
  await waitFor(() => expect(within(region).queryByText("Grace Hopper")).toBeNull());
  expect(within(region).getByRole("button", { expanded: true })).toHaveTextContent("0");
});

it("makes no directory reads without members:view and drops the previous organization's list", async () => {
  mayRead = false;
  const client = mount();
  await waitFor(() =>
    expect(client.getQueryState(qk.organizations.permissions("o-1"))?.status).toBe("success"),
  );
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/me/permissions"]);
  mayRead = true;
  await act(async () => {
    await client.invalidateQueries({ queryKey: qk.organizations.permissions("o-1") });
  });
  expect(await screen.findByText("Grace Hopper")).toBeVisible();
  mayRead = false;
  act(() => useOrgStore.setState({ activeOrgId: "o-2" }));
  expect(screen.queryByText("Grace Hopper")).toBeNull();
  await waitFor(() =>
    expect(client.getQueryState(qk.organizations.permissions("o-2"))?.status).toBe("success"),
  );
  expect(get.mock.calls.some(([path]) => path.startsWith("/orgs/o-2/members"))).toBe(false);
});

it("offers a retry instead of reporting that nobody is available when a presence read fails", async () => {
  failPresence = true;
  mount();
  const retry = await screen.findByRole("button", { name: /Retry/ });
  failPresence = false;
  await userEvent.click(retry);
  expect(await screen.findByText("Grace Hopper")).toBeVisible();
});
