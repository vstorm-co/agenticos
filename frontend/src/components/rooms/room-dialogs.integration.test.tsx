import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RoomSettingsDialog } from "./room-settings-dialog";
import { RoomRow } from "./room-row";
import { COLLEAGUES, ME, member, room, wrapper } from "@/test-utils/rooms";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { Room, RoomMember } from "@/types/room";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => mayBrowsePeople }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

let mayBrowsePeople = true;
let people: RoomMember[] = [];

beforeEach(() => {
  vi.resetAllMocks();
  mayBrowsePeople = true;
  people = [member(ME, "Ada Lovelace", "owner"), member("u-grace", "Grace Hopper")];
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ user: { id: ME } as never });
  vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) => {
    if (endpoint === "/presence") return { items: [] };
    if (endpoint === "/rooms/r-launch/members") return { items: people, total: people.length };
    if (endpoint.startsWith("/orgs/o-1/members")) return { items: COLLEAGUES, total: 3 };
    throw new Error(`unexpected GET ${endpoint}`);
  });
});

async function openMenuItem(target: Room, item: string) {
  render(
    <ul>
      <RoomRow room={target} current={false} onOpen={vi.fn()} />
    </ul>,
    { wrapper },
  );
  await userEvent.click(screen.getByRole("button", { name: `Options for ${target.name}` }));
  await userEvent.click(await screen.findByRole("menuitem", { name: item }));
}

describe("a room's people", () => {
  it("keeps the roster but hides cards and invitations without directory access", async () => {
    mayBrowsePeople = false;
    await openMenuItem(room({ my_role: "owner" }), "Members");
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Grace Hopper")).toBeVisible();
    expect(dialog.queryByRole("button", { name: /Show .* card/ })).toBeNull();
    expect(dialog.queryByRole("button", { name: "Choose people" })).toBeNull();
    expect(vi.mocked(apiClient.get).mock.calls.some(([url]) => url.startsWith("/orgs/"))).toBe(
      false,
    );
  });

  it("omits a dead invitation control when everyone already belongs", async () => {
    people.push(member("u-linus", "Linus Torvalds"));
    await openMenuItem(room({ my_role: "owner" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });
    expect(
      await within(dialog).findByRole("button", { name: "Show Linus Torvalds's card" }),
    ).toBeVisible();
    expect(within(dialog).queryByRole("button", { name: "Choose people" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Add" })).toBeNull();
  });
  it("lets nobody leave, close or archive the room everybody is in", async () => {
    await openMenuItem(room({ my_role: "owner", is_global: true }), "Members");
    const members = await screen.findByRole("dialog", { name: "People in Launch" });
    expect(await within(members).findByText("Grace Hopper")).toBeVisible();
    expect(
      within(members).getByText(/Everybody in the organization is in this room/),
    ).toBeVisible();
    expect(within(members).queryByRole("button", { name: /Leave|Remove/ })).toBeNull();
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /settings/i }));
    const settings = await screen.findByRole("dialog");
    expect(within(settings).getByLabelText("Name")).toBeVisible();
    expect(within(settings).queryByText("Who can find it")).toBeNull();
    expect(within(settings).queryByRole("button", { name: "Archive room" })).toBeNull();
  });

  it("lets its owner add a colleague who is not in it yet and take somebody out", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ items: people, total: 2 });
    await openMenuItem(room({ my_role: "owner" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });

    expect(await within(dialog).findByText("Grace Hopper")).toBeVisible();
    expect(within(dialog).getByText("Owner")).toBeVisible();
    // Nobody removes themselves: leaving is its own button.
    expect(
      within(dialog).queryByRole("button", { name: "Remove Ada Lovelace from the room" }),
    ).toBeNull();

    await userEvent.click(within(dialog).getByRole("button", { name: "Choose people" }));
    // Only colleagues outside the room are offered.
    expect(screen.queryByRole("option", { name: /Grace Hopper/ })).toBeNull();
    const linus = screen.getByRole("option", {
      name: "People in Launch: Linus Torvalds (linus@acme.test)",
    });
    // Chosen, dropped and chosen again: only what is chosen at the end is sent.
    await userEvent.click(linus);
    await userEvent.click(linus);
    await userEvent.click(linus);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/members", {
      user_ids: ["u-linus"],
    });
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Add" })).toBeDisabled());

    await userEvent.click(
      within(dialog).getByRole("button", { name: "Remove Grace Hopper from the room" }),
    );
    expect(apiClient.delete).toHaveBeenCalledWith("/rooms/r-launch/members/u-grace");
  });

  it("keeps somebody listed and says why when taking them out fails", async () => {
    vi.mocked(apiClient.delete).mockRejectedValue(
      new ApiError(403, "Only the room's owners can do this"),
    );
    await openMenuItem(room({ my_role: "owner" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });

    await userEvent.click(
      await within(dialog).findByRole("button", { name: "Remove Grace Hopper from the room" }),
    );

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(within(dialog).getByText("Grace Hopper")).toBeVisible();
  });

  it("shows a member who is not an owner the list, and no way to change it", async () => {
    people = [member("u-grace", "Grace Hopper", "owner"), member(ME, "Ada Lovelace")];
    await openMenuItem(room({ my_role: "member" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });

    expect(await within(dialog).findByText("Grace Hopper")).toBeVisible();
    expect(within(dialog).queryByRole("button", { name: "Choose people" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: /^Remove/ })).toBeNull();
    // A member does not read the organization's people for a picker they lack.
    expect(apiClient.get).not.toHaveBeenCalledWith(expect.stringMatching(/^\/orgs\//));
  });

  it("warns an owner that leaving hands the room on, and leaves when they confirm", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(undefined);
    await openMenuItem(room({ my_role: "owner" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Leave room" }));
    const confirm = await screen.findByRole("dialog", { name: "Leave Launch?" });
    expect(within(confirm).getByText(/becomes its owner/)).toBeVisible();
    await userEvent.click(within(confirm).getByRole("button", { name: "Leave room" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/leave");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(toast.success).toHaveBeenCalledWith("You left the room");
  });

  it("tells a member leaving how to come back, and keeps the room when they cancel", async () => {
    await openMenuItem(room({ my_role: "member" }), "Members");
    const dialog = await screen.findByRole("dialog", { name: "People in Launch" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Leave room" }));
    const confirm = await screen.findByRole("dialog", { name: "Leave Launch?" });
    expect(within(confirm).getByText(/join it again/)).toBeVisible();
    await userEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));

    expect(await screen.findByRole("dialog", { name: "People in Launch" })).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});

describe("a room's settings", () => {
  it("are offered to its owner alone", async () => {
    render(
      <ul>
        <RoomRow room={room({ my_role: "member" })} current={false} onOpen={vi.fn()} />
      </ul>,
      { wrapper },
    );
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));

    expect(await screen.findByRole("menuitem", { name: "Members" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Settings" })).toBeNull();
  });

  it("send only what changed, and nothing until something has", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(room({ name: "Launch 2" }));
    await openMenuItem(room({ my_role: "owner", description: "Ship it" }), "Settings");
    const dialog = await screen.findByRole("dialog", { name: "Launch settings" });
    const save = within(dialog).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();

    await userEvent.type(within(dialog).getByLabelText("Name"), " 2");
    await userEvent.clear(within(dialog).getByLabelText("Description"));
    await userEvent.click(within(dialog).getByRole("radio", { name: "Private" }));
    await userEvent.click(save);

    expect(apiClient.patch).toHaveBeenCalledWith("/rooms/r-launch", {
      name: "Launch 2",
      description: null,
      visibility: "private",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps a privacy change that arrived while the owner edited a description", async () => {
    const view = (visibility: "open" | "private") => (
      <RoomSettingsDialog
        open
        room={room({ my_role: "owner", visibility, description: null })}
        onOpenChange={vi.fn()}
      />
    );
    vi.mocked(apiClient.patch).mockResolvedValue(room({ visibility: "private" }));
    const { rerender } = render(view("open"), { wrapper });
    await userEvent.type(screen.getByLabelText("Description"), "Weekly plans");
    rerender(view("private"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(apiClient.patch).toHaveBeenCalledWith("/rooms/r-launch", {
      description: "Weekly plans",
    });
  });

  it("put a taken name under the name and keep the dialog open", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(
      new ApiError(409, "A room with this name already exists"),
    );
    await openMenuItem(room({ my_role: "owner" }), "Settings");
    const dialog = await screen.findByRole("dialog", { name: "Launch settings" });

    await userEvent.clear(within(dialog).getByLabelText("Name"));
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Board");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByText("A room with this name already exists")).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("say in a toast what went wrong when it is no field's fault", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(new ApiError(500, "Internal server error"));
    await openMenuItem(room({ my_role: "owner" }), "Settings");
    const dialog = await screen.findByRole("dialog", { name: "Launch settings" });

    await userEvent.type(within(dialog).getByLabelText("Name"), " 2");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(dialog).toBeVisible();
  });

  it("close on Escape without saving", async () => {
    await openMenuItem(room({ my_role: "owner" }), "Settings");
    await screen.findByRole("dialog", { name: "Launch settings" });

    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("archive the room", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(room({ is_archived: true }));
    await openMenuItem(room({ my_role: "owner" }), "Settings");
    const dialog = await screen.findByRole("dialog", { name: "Launch settings" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Archive room" }));

    expect(apiClient.patch).toHaveBeenCalledWith("/rooms/r-launch", { is_archived: true });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});
