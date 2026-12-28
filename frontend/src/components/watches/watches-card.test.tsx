import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WatchConnection } from "@/hooks/use-watches";
import { WatchesCard, useCanWatch } from "./watches-card";
import type { Watch } from "@/lib/watches-api";

/**
 * The person's watches under Routines (#2301): what each looks for, in which
 * account and how often, when it last looked and what of its findings waits,
 * why one that is on is not being read, and pausing, changing and removing them.
 */

const state = vi.hoisted(() => ({
  orgOn: true as boolean | undefined,
  connections: [{ id: "c-gh", authorized: true }] as { id: string; authorized: boolean }[],
  watchableAccounts: [] as WatchConnection[],
  watches: [] as Watch[],
  update: vi.fn(),
  remove: vi.fn(),
  archive: vi.fn(),
  unarchive: vi.fn(),
  dialog: vi.fn(),
  loading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  push: vi.fn(),
  watchOptions: [] as ({ includeArchived?: boolean } | undefined)[],
}));
const toastSuccess = vi.hoisted(() => vi.fn());
const toastError = vi.hoisted(() => vi.fn());

vi.mock("@/hooks", () => ({
  useAgents: () => ({
    agents: [{ id: "a-monitor", name: "Monitor", can_run: true, current_version_id: "v1" }],
  }),
  useOrganizations: () => ({
    activeOrg: state.orgOn === undefined ? null : { proactive_watches_enabled: state.orgOn },
  }),
  useMcpConnections: () => ({ connections: state.connections }),
  useMcpCatalog: () => ({
    servers: [{ key: "github", name: "GitHub", icon: "github", url: null }],
  }),
}));
vi.mock("@/hooks/use-watches", () => ({
  useWatchConnections: () => ({ connections: state.watchableAccounts }),
  useWatches: (options?: { includeArchived?: boolean }) => {
    state.watchOptions.push(options);
    return {
      watches: state.watches,
      isLoading: state.loading,
      error: state.error,
      refetch: state.refetch,
      update: state.update,
      remove: state.remove,
      archive: state.archive,
      unarchive: state.unarchive,
    };
  },
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: state.push }),
  usePathname: () => "/routines",
}));
vi.mock("./watch-dialog", () => ({
  WatchDialog: (props: { watch?: Watch; onOpenChange: (open: boolean) => void }) => {
    state.dialog(props);
    return (
      <div role="dialog" aria-label={props.watch ? `Editing ${props.watch.title}` : "New watch"}>
        <button type="button" onClick={() => props.onOpenChange(false)}>
          Close
        </button>
      </div>
    );
  },
}));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));

const watch = (overrides: Partial<Watch> = {}): Watch => ({
  id: "w1",
  agent_id: "a-monitor",
  environment_id: null,
  pinned_version_id: null,
  source_conversation_id: null,
  ends_at: null,
  connection_id: "c-gh",
  connection_name: "github",
  server: "github",
  preset_key: null,
  title: "Reviews",
  instructions: "Waiting on me",
  exclusions: [],
  urgent: false,
  interval_minutes: 60,
  is_active: true,
  stopped: null,
  next_run_at: "2026-10-22T10:00:00Z",
  last_run_at: null,
  last_attempt_at: null,
  last_attempt_status: null,
  waiting: 0,
  created_at: "2026-10-22T09:00:00Z",
  ...overrides,
});

const githubAccount: WatchConnection = {
  id: "c-gh",
  name: "GitHub",
  label: null,
  catalog_key: "github",
};
const nativeAccount: WatchConnection = {
  id: "c-google",
  name: "Google",
  label: "Work calendar",
  catalog_key: "google",
  products: ["google_calendar"],
};

beforeEach(() => {
  state.orgOn = true;
  state.connections = [{ id: "c-gh", authorized: true }];
  state.watchableAccounts = [githubAccount];
  state.watches = [];
  state.update.mockReset().mockResolvedValue(undefined);
  state.remove.mockReset().mockResolvedValue(undefined);
  state.archive.mockReset().mockResolvedValue(undefined);
  state.unarchive.mockReset().mockResolvedValue(undefined);
  state.dialog.mockReset();
  state.loading = false;
  state.error = null;
  state.refetch.mockReset();
  state.push.mockReset();
  state.watchOptions = [];
  toastSuccess.mockReset();
  toastError.mockReset();
});

const onNew = vi.fn();

describe("WatchesCard", () => {
  it("shows only this agent’s watches and current authorized chat references", () => {
    state.watches = [
      watch(),
      watch({ id: "w2", agent_id: "another-agent", title: "Another responsibility" }),
    ];
    const { unmount } = render(<WatchesCard agentId="a-monitor" />);
    expect(screen.getByText("Reviews")).toBeVisible();
    expect(screen.queryByText("Another responsibility")).not.toBeInTheDocument();
    unmount();
    render(<WatchesCard watchId="removed-id" />);
    expect(screen.getByText("This watch is no longer available.")).toBeVisible();
    expect(screen.queryByText("Reviews")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Monitor and inform" })).not.toBeInTheDocument();
  });
  it.each([
    ["source_unavailable", "Source unavailable — no successful check."],
    ["access_revoked", "Access unavailable — check the account and organization permissions."],
    ["not_completed", "Check did not complete — review Activity and budget settings."],
  ] as const)("shows %s as an unsuccessful attempt, not an empty check", (status, message) => {
    state.watches = [
      watch({ last_attempt_status: status, last_attempt_at: new Date().toISOString() }),
    ];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.getByRole("status")).toHaveTextContent("Last attempt just now");
    expect(screen.queryByText(/first look within a minute/)).toBeNull();
    expect(screen.queryByText(/looked just now/)).toBeNull();
  });

  it("shows a later failure even after an earlier successful check", () => {
    state.watches = [
      watch({
        last_run_at: "2026-10-22T09:00:00Z",
        last_attempt_status: "source_unavailable",
        last_attempt_at: new Date().toISOString(),
      }),
    ];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByRole("status")).toHaveTextContent("Source unavailable");
    expect(screen.queryByText(/looked/)).toBeNull();
  });

  it("a successful no-change check clears the failure message", () => {
    state.watches = [
      watch({
        last_run_at: new Date().toISOString(),
        last_attempt_at: new Date().toISOString(),
        last_attempt_status: "completed",
      }),
    ];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByText("Every hour · looked just now")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says the organization has watches off, and still lists what is stopped by it", () => {
    state.orgOn = undefined;
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByText("Watches are off")).toBeInTheDocument();

    state.watches = [watch({ stopped: "watches_off" })];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByText("Off for the organization")).toBeInTheDocument();
  });

  it("sends a person with no account to connect one, and one with a native account to start", async () => {
    state.connections = [];
    state.watchableAccounts = [];
    const { unmount } = render(<WatchesCard onNew={onNew} />);
    await userEvent.click(screen.getByRole("button", { name: "Open MCP servers" }));
    expect(state.push).toHaveBeenCalledWith("/mcp-servers");
    unmount();

    state.watchableAccounts = [nativeAccount];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getByText("No watches yet", { selector: "p" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Monitor and inform" }));
    expect(onNew).toHaveBeenCalled();
  });

  it("counts nothing while the list loads", () => {
    state.loading = true;
    render(<WatchesCard onNew={onNew} />);
    expect(screen.queryByText(/watches?$/)).toBeNull();
  });

  it("lists each with its account, how often and when it looked, and what of it waits", () => {
    state.watches = [
      watch({ urgent: true, waiting: 2, last_run_at: new Date().toISOString() }),
      watch({
        id: "w2",
        title: "Custom",
        server: null,
        connection_name: "Our wiki",
        interval_minutes: 1440,
        is_active: false,
        stopped: "connection_disabled",
      }),
      watch({ id: "w3", title: "Work reviews", connection_name: "Work" }),
    ];
    render(<WatchesCard onNew={onNew} />);

    expect(screen.getByText("3 watches")).toBeInTheDocument();
    expect(screen.getAllByText("GitHub")).toHaveLength(1);
    expect(screen.getByText("Every hour · looked just now")).toBeInTheDocument();
    expect(screen.getByText("Our wiki")).toBeInTheDocument();
    expect(screen.getByText("Daily")).toBeInTheDocument();
    expect(screen.getByText("GitHub (Work)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2 in your inbox" })).toHaveAttribute(
      "href",
      "/inbox?filter=watches",
    );
    expect(screen.getByRole("link", { name: "What they found" })).toHaveAttribute(
      "href",
      "/inbox?filter=watches",
    );
    expect(screen.getByText("Urgent at once")).toBeInTheDocument();
    // A paused watch is not "stopped by the organization": it is paused.
    expect(screen.queryByText("Connection off")).toBeNull();
  });

  it("pauses, resumes, edits and removes one", async () => {
    state.watches = [watch(), watch({ id: "w2", title: "Paused one", is_active: false })];
    render(<WatchesCard onNew={onNew} />);

    await userEvent.hover(screen.getByRole("switch", { name: "Watch Reviews" }));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Pause");
    await userEvent.unhover(screen.getByRole("switch", { name: "Watch Reviews" }));
    await userEvent.click(screen.getByRole("switch", { name: "Watch Reviews" }));
    expect(state.update).toHaveBeenLastCalledWith({ id: "w1", changes: { is_active: false } });
    await waitFor(() => expect(toastSuccess).toHaveBeenLastCalledWith("Paused"));
    await userEvent.click(screen.getByRole("switch", { name: "Watch Paused one" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenLastCalledWith("Watching again"));

    await userEvent.click(screen.getByRole("button", { name: "Edit Reviews" }));
    expect(screen.getByRole("dialog", { name: "Editing Reviews" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Stop watching Reviews" }));
    expect(state.remove).toHaveBeenCalledWith("w1");
    await waitFor(() => expect(toastSuccess).toHaveBeenLastCalledWith("Stopped watching"));
  });

  it("archives one, and offers an archived one restore and removal and nothing else", async () => {
    state.watches = [
      watch(),
      watch({ id: "w2", title: "Old", is_active: false, archived_at: "2026-12-01" }),
    ];
    render(<WatchesCard onNew={onNew} />);

    await userEvent.click(screen.getByRole("button", { name: "Archive Reviews" }));
    expect(state.archive).toHaveBeenCalledWith("w1");
    await waitFor(() => expect(toastSuccess).toHaveBeenLastCalledWith("Watch archived"));

    const old = screen.getByText("Old").closest("li")!;
    expect(within(old).getByText("Archived")).toBeVisible();
    expect(within(old).queryByRole("switch")).toBeNull();
    expect(within(old).queryByRole("button", { name: "Edit Old" })).toBeNull();
    await userEvent.click(within(old).getByRole("button", { name: "Restore Old" }));
    expect(state.unarchive).toHaveBeenCalledWith("w2");
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenLastCalledWith(
        "Watch restored. It is paused until you switch it on",
      ),
    );
  });

  it("shows a watch a chat result names even once it is archived, with Restore", () => {
    state.watches = [watch({ is_active: false, archived_at: "2026-12-01" })];
    render(<WatchesCard watchId="w1" />);

    expect(state.watchOptions.at(-1)).toEqual({ includeArchived: true });
    expect(screen.getByRole("button", { name: "Restore Reviews" })).toBeVisible();
  });

  it("asks for archived watches only for a chat result", () => {
    render(<WatchesCard onNew={onNew} />);
    expect(state.watchOptions.at(-1)).toEqual({ includeArchived: false });
  });

  it("says when the account's sign-in lapsed, which a look cannot read through", () => {
    state.connections = [{ id: "c-gh", authorized: false }];
    state.watches = [watch(), watch({ id: "w2", title: "Paused", is_active: false })];
    render(<WatchesCard onNew={onNew} />);
    expect(screen.getAllByText("Sign in to it again")).toHaveLength(1);
  });

  it("toasts a change the server refused", async () => {
    state.watches = [watch()];
    state.remove.mockRejectedValue(new Error("Server down"));
    render(<WatchesCard onNew={onNew} />);
    const row = screen.getByText("Reviews").closest("li")!;
    await userEvent.click(within(row).getByRole("button", { name: "Stop watching Reviews" }));
    await waitFor(() => expect(toastError).toHaveBeenCalled());
  });
});

describe("useCanWatch", () => {
  function Probe() {
    return <p>{String(useCanWatch())}</p>;
  }

  it("allows a native-only account when the organization enables watches", () => {
    state.connections = [];
    state.watchableAccounts = [nativeAccount];
    const { rerender } = render(<Probe />);
    expect(screen.getByText("true")).toBeInTheDocument();

    state.orgOn = false;
    rerender(<Probe />);
    expect(screen.getByText("false")).toBeInTheDocument();

    state.orgOn = true;
    state.watchableAccounts = [];
    rerender(<Probe />);
    expect(screen.getByText("false")).toBeInTheDocument();
  });
});

it("does not present a failed watch read as a prompt to create a new watch", async () => {
  state.error = new Error("unavailable");
  render(<WatchesCard onNew={vi.fn()} />);
  expect(screen.queryByText("No watches yet")).toBeNull();
  expect(screen.getByText("Something went wrong")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetch).toHaveBeenCalledOnce();
});
