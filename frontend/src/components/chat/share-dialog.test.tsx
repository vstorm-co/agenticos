import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ShareDialog, sharedPerson, toPermission } from "./share-dialog";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import type { OrganizationMember } from "@/types";

const shareConversation = vi.fn();
const fetchShares = vi.fn();
const revokeShare = vi.fn();
const changePermission = vi.fn();
const listedMembers = vi.fn<() => OrganizationMember[]>(() => []);
const listedShares = vi.fn<() => Record<string, unknown>[]>(() => []);
const sharesError = vi.fn<() => string | null>(() => null);
const sharesLoading = vi.fn<() => boolean>(() => false);
const membersError = vi.fn<() => string | null>(() => null);
const fetchMembers = vi.fn();

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks", () => ({
  useConversationShares: () => ({
    shares: listedShares(),
    isLoading: sharesLoading(),
    error: sharesError(),
    shareConversation,
    fetchShares,
    revokeShare,
    changePermission,
  }),
  useMembers: () => ({
    members: listedMembers(),
    error: membersError(),
    fetchMembers,
  }),
}));
// Imported by its own path rather than through the barrel, so it is mocked by
// that path too.
vi.mock("@/hooks/use-copy-to-clipboard", () => ({
  useCopyToClipboard: () => ({ copy: copySpy, copied: false }),
}));
vi.mock("@/stores", () => ({
  useOrgStore: (pick: (state: unknown) => unknown) => pick({ activeOrgId: "org-1" }),
  // The reader is never a candidate - sharing with yourself is refused - so the
  // dialog has to know who they are.
  useAuthStore: (pick: (state: unknown) => unknown) => pick({ user: { id: "u-me" } }),
}));

const member = (userId: string, email: string, fullName: string | null = null) =>
  ({
    id: `m-${userId}`,
    organization_id: "org-1",
    user_id: userId,
    role: "member",
    is_app_admin: false,
    email,
    full_name: fullName,
    avatar_url: null,
    avatar_color: null,
    joined_at: "2026-01-01T00:00:00Z",
    source: "manual",
  }) satisfies OrganizationMember;

const MEMBERS: OrganizationMember[] = [
  member("u1", "sam@example.com", "Sam Fisher"),
  member("u2", "nina@example.com", "Nina Vale"),
];

const copySpy = vi.fn(async () => true);

function renderDialog() {
  render(<ShareDialog conversationId="c1" open onOpenChange={vi.fn()} />);
}

beforeEach(() => {
  vi.clearAllMocks();
  listedMembers.mockReturnValue(MEMBERS);
  listedShares.mockReturnValue([]);
  membersError.mockReturnValue(null);
  sharesError.mockReturnValue(null);
  sharesLoading.mockReturnValue(false);
  shareConversation.mockResolvedValue({ id: "s-1" });
  revokeShare.mockResolvedValue(undefined);
  changePermission.mockResolvedValue({});
});

async function openPicker() {
  await userEvent.click(screen.getByRole("button", { name: /Choose someone|Sam|Nina/ }));
}

async function pick(name: RegExp) {
  await openPicker();
  await userEvent.click(screen.getByRole("option", { name }));
}

describe("toPermission", () => {
  it("takes the two levels a conversation has", () => {
    expect(toPermission("view")).toBe("view");
    expect(toPermission("edit")).toBe("edit");
  });

  it("refuses anything else rather than defaulting", () => {
    // Radix hands back a plain string. A level the catalog does not know is a
    // bug in the caller, and defaulting would grant whichever one is first.
    expect(() => toPermission("owner")).toThrow(/Unknown conversation permission/);
  });
});

describe("sharedPerson", () => {
  it("draws a share as the member it names", () => {
    const person = sharedPerson(
      { id: "s-1", shared_with: "u1", permission: "view" } as never,
      MEMBERS,
    );

    expect(person).toMatchObject({ user_id: "u1", email: "sam@example.com" });
  });

  it("falls back to the address for a share whose member is gone", () => {
    // Still revocable, which is what the row is for.
    const person = sharedPerson(
      {
        id: "s-1",
        shared_with: "u-9",
        shared_with_email: "gone@example.com",
        permission: "view",
      } as never,
      MEMBERS,
    );

    expect(person).toMatchObject({ user_id: "u-9", email: "gone@example.com" });
  });

  it("keys a share that names only an address on the share itself", () => {
    // It still has to be revocable, and the row needs a stable key.
    const person = sharedPerson(
      { id: "s-7", shared_with_email: "invited@example.com", permission: "view" } as never,
      MEMBERS,
    );

    expect(person).toMatchObject({ user_id: "s-7", email: "invited@example.com" });
  });

  it("answers with nobody for a link", () => {
    expect(
      sharedPerson({ id: "s-2", share_token: "tok", permission: "view" } as never, MEMBERS),
    ).toBeNull();
  });
});

describe("choosing who to share with", () => {
  it("has no email field at all", () => {
    // The whole of #931: a blank box you had to already know the answer to fill,
    // and every mistyped address a 404.
    renderDialog();

    expect(screen.queryByLabelText("Email address")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("offers the organization before anything is typed", async () => {
    renderDialog();

    await openPicker();

    expect(screen.getByRole("option", { name: /Sam Fisher/ })).toBeVisible();
    expect(screen.getByRole("option", { name: /Nina Vale/ })).toBeVisible();
  });

  it("says who is chosen, on the thing you press", async () => {
    renderDialog();

    await pick(/Nina Vale/);

    expect(screen.getByRole("button", { name: "Nina Vale" })).toBeVisible();
  });

  it("does not offer somebody who already has access", async () => {
    // Offering them again is a row that answers "already shared" after the click
    // rather than before it.
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    renderDialog();

    await openPicker();

    expect(screen.queryByRole("option", { name: /Sam Fisher/ })).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Nina Vale/ })).toBeVisible();
  });

  it("does not offer the reader themselves", async () => {
    // The server refuses `shared_with == shared_by`, so offering the row is a
    // refusal after the click rather than an option that cannot be taken.
    listedMembers.mockReturnValue([...MEMBERS, member("u-me", "me@example.com", "Me")]);
    renderDialog();

    await openPicker();

    expect(screen.queryByRole("option", { name: /me@example.com/ })).not.toBeInTheDocument();
  });

  it("names a member with no name by their whole address", async () => {
    // Two colleagues called `alex` in different domains were the same row: the
    // fallback used to strip the domain, and the row omits the address beneath a
    // nameless account precisely because the line above it is the address.
    listedMembers.mockReturnValue([
      member("u3", "alex@corp.example"),
      member("u4", "alex@vendor.example"),
    ]);
    renderDialog();

    await openPicker();

    expect(screen.getByRole("option", { name: /alex@corp.example/ })).toBeVisible();
    expect(screen.getByRole("option", { name: /alex@vendor.example/ })).toBeVisible();
  });

  it("will not submit a pick the refreshed shares took away", async () => {
    // The picker stays usable while the shares are refetched, so somebody can
    // choose a person the answer then reveals already has access. The button is
    // enabled on the *chosen member*, not on the id, so there is nothing left to
    // submit when they leave the list.
    renderDialog();
    await pick(/Sam Fisher/);
    expect(screen.getByRole("button", { name: /^Share$/ })).toBeEnabled();

    // The refetch lands - Sam already has access, so he leaves `candidates` - and
    // the next thing the reader touches renders the dialog with him gone.
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    await userEvent.click(screen.getByRole("combobox", { name: "Access level" }));
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    expect(screen.getByRole("button", { name: /^Share$/ })).toBeDisabled();
  });

  it("says so when the people could not be read, and offers a retry", async () => {
    // The picker is the only way to name somebody, so a failed members request
    // would otherwise be an empty disabled control with no explanation and
    // nothing to press.
    listedMembers.mockReturnValue([]);
    membersError.mockReturnValue("boom");
    renderDialog();

    expect(screen.getByText(/could not be read/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(fetchMembers).toHaveBeenCalled();
  });

  it("holds recipient and permission choices while the current share is being saved", async () => {
    let finish = () => {};
    const saving = new Promise<void>((resolve) => {
      finish = resolve;
    });
    shareConversation.mockReturnValueOnce(saving);
    renderDialog();
    await pick(/Nina Vale/);
    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));
    expect(screen.getByRole("button", { name: "Nina Vale" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Access level" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Share$/ })).toBeDisabled();
    await act(async () => {
      finish();
    });
    expect(screen.getByRole("combobox", { name: "Access level" })).toBeEnabled();
  });

  it("shares with the id the picker holds, not an address", async () => {
    // `shared_with` has always been accepted beside `shared_with_email`, so
    // this is a client change rather than a contract one - and it cannot name
    // somebody outside the organization.
    renderDialog();
    await pick(/Nina Vale/);

    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));

    expect(shareConversation).toHaveBeenCalledWith("c1", {
      shared_with: "u2",
      permission: "view",
    });
  });

  it("cannot be pressed until somebody is picked", async () => {
    // The disabled state *is* the guard: a handler that re-checked would hold a
    // branch nothing can reach.
    renderDialog();

    expect(screen.getByRole("button", { name: /^Share$/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));

    expect(shareConversation).not.toHaveBeenCalled();
  });

  it("says what the level permits, and changes when it changes", async () => {
    // "Edit" on a conversation is not obvious: it carries renaming, archiving,
    // deleting the thread and appending turns.
    renderDialog();
    const level = screen.getByRole("combobox", { name: "Access level" });
    expect(level).toHaveAttribute("title", expect.stringMatching(/^View lets them read/));

    await userEvent.click(level);
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    expect(level).toHaveAttribute("title", expect.stringMatching(/^Edit lets them rename/));
  });
});

describe("sharing a conversation", () => {
  it("reads who it is already shared with, when it opens", () => {
    // The dialog is the only place a share can be revoked, so it has to know
    // about the ones that exist.
    renderDialog();

    expect(fetchShares).toHaveBeenCalledWith("c1");
  });

  it("reads nothing for a conversation the server has not saved yet", () => {
    render(<ShareDialog conversationId="" open onOpenChange={vi.fn()} />);

    expect(fetchShares).not.toHaveBeenCalled();
  });

  it("reads nothing while it is closed", () => {
    render(<ShareDialog conversationId="c1" open={false} onOpenChange={vi.fn()} />);

    expect(fetchShares).not.toHaveBeenCalled();
  });

  it("shares at the access level that was chosen", async () => {
    // View and edit are different grants; defaulting to edit would hand somebody
    // more than was asked for.
    renderDialog();
    await pick(/Sam Fisher/);
    await userEvent.click(screen.getByRole("combobox", { name: "Access level" }));
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));

    expect(shareConversation).toHaveBeenCalledWith("c1", {
      shared_with: "u1",
      permission: "edit",
    });
  });

  it("clears the choice on success, so the next share starts clean", async () => {
    const { toast } = await import("sonner");
    renderDialog();
    await pick(/Sam Fisher/);

    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));

    expect(screen.getByRole("button", { name: "Choose someone" })).toBeVisible();
    expect(toast.success).toHaveBeenCalledWith("Conversation shared");
  });

  it("keeps the choice when the share is refused, and says why", async () => {
    const { toast } = await import("sonner");
    shareConversation.mockRejectedValue(new Error("Not in this organization"));
    renderDialog();
    await pick(/Sam Fisher/);

    await userEvent.click(screen.getByRole("button", { name: /^Share$/ }));

    expect(toast.error).toHaveBeenCalledWith("Not in this organization");
    expect(screen.getByRole("button", { name: "Sam Fisher" })).toBeVisible();
  });
});

/** Pick who can open it from the general access row. */
async function setGeneralAccess(option: string) {
  await userEvent.click(screen.getByRole("combobox", { name: "General access" }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
}

describe("sharing by link", () => {
  it("builds the link from the token the server minted", async () => {
    // Only the server can mint one, and only this response carries it.
    const { toast } = await import("sonner");
    shareConversation.mockResolvedValue({ id: "s-1", share_token: "tok-123" });
    renderDialog();

    await setGeneralAccess("Anyone with the link can view");

    expect(shareConversation).toHaveBeenCalledWith("c1", {
      generate_link: true,
      permission: "view",
    });
    await userEvent.click(await screen.findByRole("button", { name: "Copy link" }));
    expect(copySpy).toHaveBeenCalledWith(`${window.location.origin}/shared/tok-123`);
    expect(toast.success).toHaveBeenCalledWith("Share link generated");
  });

  it("says so when the clipboard refuses the link", async () => {
    const { toast } = await import("sonner");
    shareConversation.mockResolvedValue({ id: "s-1", share_token: "tok-123" });
    copySpy.mockResolvedValueOnce(false);
    renderDialog();

    await setGeneralAccess("Anyone with the link can view");
    await userEvent.click(await screen.findByRole("button", { name: "Copy link" }));

    expect(toast.error).toHaveBeenCalledWith("Copy failed");
  });

  it("offers a copy only once there is a link to copy", () => {
    renderDialog();

    expect(screen.queryByRole("button", { name: "Copy link" })).toBeNull();
  });

  it("stops offering the link once access is restricted again", async () => {
    shareConversation.mockResolvedValue({ id: "s-1", share_token: "tok-123" });
    renderDialog();
    await setGeneralAccess("Anyone with the link can view");
    await screen.findByRole("button", { name: "Copy link" });

    await setGeneralAccess("Restricted");

    expect(revokeShare).toHaveBeenCalledWith("c1", "s-1");
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
  });

  it("shows nothing when the server answered without a token", async () => {
    // A response with no token is not a link; showing the origin alone would be a
    // link to the app's front page.
    shareConversation.mockResolvedValue({ id: "s-1" });
    renderDialog();

    await setGeneralAccess("Anyone with the link can view");

    expect(screen.queryByRole("button", { name: "Copy link" })).toBeNull();
  });

  it("says why a link could not be minted", async () => {
    const { toast } = await import("sonner");
    shareConversation.mockRejectedValue(new Error("Link sharing is off for this organization"));
    renderDialog();

    await setGeneralAccess("Anyone with the link can view");

    expect(toast.error).toHaveBeenCalledWith("Link sharing is off for this organization");
  });

  it("mints a view-only link whatever the level above it says", async () => {
    // A token reaches exactly one route - `GET /conversations/shared/{token}` -
    // so there is no token-authorised write to grant. An `edit` link would
    // promise renaming, archiving and appending that the surface cannot do, and
    // the level select is about a *person* (#931).
    shareConversation.mockResolvedValue({ id: "s-1", share_token: "tok" });
    renderDialog();
    await userEvent.click(screen.getByRole("combobox", { name: "Access level" }));
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    await setGeneralAccess("Anyone with the link can view");

    expect(shareConversation).toHaveBeenCalledWith("c1", {
      generate_link: true,
      permission: "view",
    });
  });

  it("says who can open it before any link exists, and nothing more", () => {
    renderDialog();

    expect(screen.getByRole("combobox", { name: "General access" })).toHaveTextContent(
      "Restricted",
    );
    // No description promising a public link while access is Restricted.
    expect(screen.queryByText(/public link/i)).toBeNull();
  });
});

describe("who it is shared with", () => {
  it("lists each share as a person, with its level in words", () => {
    listedShares.mockReturnValue([
      { id: "s-1", shared_with: "u1", permission: "view" },
      { id: "s-2", share_token: "tok", permission: "edit" },
      { id: "s-3", shared_with: "u-9", permission: "view" },
    ]);
    renderDialog();

    // The member as the rest of the product draws one: the name, and the
    // address beneath it.
    expect(screen.getByText("Sam Fisher")).toBeInTheDocument();
    expect(screen.getByText("sam@example.com")).toBeInTheDocument();
    // A share the server could only resolve to a user id is shown by that id
    // rather than dropped - it still has to be revocable.
    expect(screen.getByText("u-9")).toBeInTheDocument();
    // A link share is the general access, not a person in the list.
    expect(screen.getByRole("combobox", { name: "General access" })).toHaveTextContent(
      "Anyone with the link can view",
    );
    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
    // The catalog's word, capitalised - not the API's raw `"view"`.
    expect(screen.getAllByText("View").length).toBeGreaterThan(0);
    expect(screen.queryByText("view")).toBeNull();
  });

  it("says nothing at all when it is shared with nobody", () => {
    renderDialog();

    expect(screen.queryByText("Shared with")).toBeNull();
  });

  it("revokes the share whose button was pressed", async () => {
    const { toast } = await import("sonner");
    listedShares.mockReturnValue([
      { id: "s-1", shared_with: "u1", permission: "view" },
      { id: "s-2", shared_with: "u2", permission: "view" },
    ]);
    renderDialog();

    const [, second] = screen.getAllByRole("button", { name: "Revoke access" });
    await userEvent.click(second!);

    expect(revokeShare).toHaveBeenCalledWith("c1", "s-2");
    expect(toast.success).toHaveBeenCalledWith("Access revoked");
  });

  it("turns the link off from the general access row", async () => {
    listedShares.mockReturnValue([{ id: "s-link", share_token: "tok", permission: "view" }]);
    renderDialog();

    await setGeneralAccess("Restricted");

    expect(revokeShare).toHaveBeenCalledWith("c1", "s-link");
  });

  it("turns a person's view into edit in place", async () => {
    const { toast } = await import("sonner");
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    renderDialog();

    await userEvent.click(screen.getByRole("combobox", { name: "Access level for Sam Fisher" }));
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    expect(changePermission).toHaveBeenCalledWith("c1", "s-1", "edit");
    expect(toast.success).toHaveBeenCalledWith("Access changed");
  });

  it("asks nothing when the level picked is the one it has", async () => {
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    renderDialog();

    await userEvent.click(screen.getByRole("combobox", { name: "Access level for Sam Fisher" }));
    await userEvent.click(screen.getByRole("option", { name: "View" }));

    expect(changePermission).not.toHaveBeenCalled();
  });

  it("says why a change was refused", async () => {
    const { toast } = await import("sonner");
    changePermission.mockRejectedValue(new Error("Only the conversation owner can change a share"));
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    renderDialog();

    await userEvent.click(screen.getByRole("combobox", { name: "Access level for Sam Fisher" }));
    await userEvent.click(screen.getByRole("option", { name: "Edit" }));

    expect(toast.error).toHaveBeenCalledWith("Only the conversation owner can change a share");
  });

  it("says why a revoke was refused", async () => {
    const { toast } = await import("sonner");
    revokeShare.mockRejectedValue(new Error("Not yours to revoke"));
    listedShares.mockReturnValue([{ id: "s-1", shared_with: "u1", permission: "view" }]);
    renderDialog();

    await userEvent.click(screen.getByRole("button", { name: "Revoke access" }));

    expect(toast.error).toHaveBeenCalledWith("Not yours to revoke");
  });
});

it("distinguishes a failing shares read from nobody having access and offers retry", async () => {
  sharesError.mockReturnValue("Could not read access");
  renderDialog();
  expect(screen.getByRole("alert")).toHaveTextContent("Could not read access");
  expect(screen.queryByText("Not shared with anyone yet")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(fetchShares).toHaveBeenCalledWith("c1");
});

it("shows loading rather than an empty access list while shares are being read", () => {
  sharesLoading.mockReturnValue(true);
  renderDialog();
  expect(screen.getByRole("status")).toHaveTextContent("Loading");
});

it("replaces sheet content with sharing and returns without opening another dialog", async () => {
  const user = userEvent.setup();
  const onOpenChange = vi.fn();
  render(
    <Sheet open onOpenChange={vi.fn()}>
      <SheetContent>
        <SheetTitle>Chats</SheetTitle>
        <ShareDialog conversationId="c1" open embedded onOpenChange={onOpenChange} />
      </SheetContent>
    </Sheet>,
  );
  const sheet = screen.getByRole("dialog", { name: "Chats" });
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
  expect(within(sheet).getByRole("heading", { name: "Share conversation" })).toBeVisible();
  await user.click(within(sheet).getByRole("button", { name: "Back" }));
  expect(onOpenChange).toHaveBeenCalledWith(false);
  expect(shareConversation).not.toHaveBeenCalled();
  expect(revokeShare).not.toHaveBeenCalled();
});
