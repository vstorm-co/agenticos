import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ArchivedMcpConnections } from "./archived-mcp-connections";

type Listing = {
  connections: { id: string; name: string; label: string | null; archived_at: string | null }[];
  isLoading: boolean;
  error: Error | null;
  refetch: ReturnType<typeof vi.fn>;
};

const state = vi.hoisted(() => ({
  organization: null as unknown as Listing,
  personal: null as unknown as Listing,
  enabled: [] as [string, boolean | undefined][],
  restore: vi.fn(),
  remove: vi.fn(),
}));
vi.mock("@/hooks/use-mcp-connection-archive", () => ({
  useArchivedMcpConnections: (scope: "organization" | "personal", enabled?: boolean) => {
    state.enabled.push([scope, enabled]);
    return scope === "organization" ? state.organization : state.personal;
  },
  useMcpConnectionArchive: (scope: string) => ({
    restore: { mutate: (id: string) => state.restore(scope, id), isPending: false },
    remove: { mutateAsync: (id: string) => state.remove(scope, id), isPending: false },
  }),
}));

function listing(overrides: Partial<Listing> = {}): Listing {
  return { connections: [], isLoading: false, error: null, refetch: vi.fn(), ...overrides };
}

beforeEach(() => {
  state.organization = listing();
  state.personal = listing();
  state.enabled = [];
  state.restore.mockReset();
  state.remove.mockReset();
});

it("lists the organization's and the member's own archived connections, and restores one", async () => {
  state.organization = listing({
    connections: [{ id: "o1", name: "linear", label: null, archived_at: "2026-12-01T10:00:00Z" }],
  });
  state.personal = listing({
    connections: [{ id: "p1", name: "github", label: "My GitHub", archived_at: null }],
  });
  render(<ArchivedMcpConnections canManageOrganization />);

  expect(screen.getByText("linear")).toBeVisible();
  expect(screen.getByText(/The organization's/)).toBeVisible();
  expect(screen.getByText(/Archived Dec 1, 2026/)).toBeVisible();
  expect(screen.getByText("My GitHub")).toBeVisible();
  expect(screen.getByText("Yours")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Restore linear" }));

  expect(state.restore).toHaveBeenCalledWith("organization", "o1");
  expect(state.enabled).toContainEqual(["organization", true]);
});

it("reads no organization connections for a member who may not manage them", () => {
  render(<ArchivedMcpConnections canManageOrganization={false} />);

  expect(state.enabled).toContainEqual(["organization", false]);
  expect(screen.getByText("No archived connections")).toBeVisible();
});

it("deletes a connection only after the confirmation, and keeps it open on a refusal", async () => {
  state.personal = listing({
    connections: [{ id: "p1", name: "github", label: null, archived_at: null }],
  });
  state.remove.mockRejectedValueOnce(new Error("refused")).mockResolvedValueOnce(undefined);
  render(<ArchivedMcpConnections canManageOrganization={false} />);

  await userEvent.click(screen.getByRole("button", { name: "Delete github" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  expect(screen.getByRole("dialog")).toBeVisible();
  await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

  expect(state.remove).toHaveBeenCalledTimes(2);
  expect(state.remove).toHaveBeenCalledWith("personal", "p1");
});

it("shows the wait, and a failed read with a retry for both lists", async () => {
  state.personal = listing({ isLoading: true });
  const { unmount } = render(<ArchivedMcpConnections canManageOrganization />);
  expect(screen.queryByText("No archived connections")).toBeNull();
  unmount();

  state.personal = listing();
  state.organization = listing({ error: new Error("boom") });
  render(<ArchivedMcpConnections canManageOrganization />);
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));

  expect(state.organization.refetch).toHaveBeenCalled();
  expect(state.personal.refetch).toHaveBeenCalled();
});
