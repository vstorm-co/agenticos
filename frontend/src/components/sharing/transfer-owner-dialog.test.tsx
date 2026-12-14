import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type { OwnerTarget } from "@/lib/ownership";
import { useAuthStore } from "@/stores/auth-store";
import type { OrganizationMember, User } from "@/types";
import type { PermissionScope } from "@/types/permissions";
import { TransferOwnerButton } from "./transfer-owner-button";
import { TransferOwnerDialog } from "./transfer-owner-dialog";

/**
 * Handing something to another member: who is offered, what the second step says for
 * the kind, what is sent, and the Undo only a caller who may hand over anybody's gets.
 */

vi.mock("@/lib/api-client", () => ({ apiClient: { put: vi.fn() } }));
let members: OrganizationMember[];
vi.mock("@/hooks", () => ({ useMembers: () => ({ members }) }));
let editScope: PermissionScope = "own";
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ scopeOf: () => editScope }),
  useRoleCatalog: () => ({ catalog: undefined }),
}));
const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => toastSuccess(...args),
    error: (...args: unknown[]) => toastError(...args),
  },
}));

function member(userId: string, email: string): OrganizationMember {
  return { id: `m-${userId}`, user_id: userId, role: "member", email, full_name: null } as never;
}

function signIn(id: string, impersonating = false) {
  useAuthStore.setState({
    user: { id, impersonation: impersonating ? { by: "x" } : null } as unknown as User,
  });
}

function renderWith(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const AGENT: OwnerTarget = { kind: "agent", id: "a1" };
const ROUTINE: OwnerTarget = { kind: "routine", agentId: "a1", id: "t1" };

async function pickAndContinue(email: string) {
  await userEvent.click(screen.getByRole("combobox"));
  await userEvent.click(await screen.findByRole("option", { name: email }));
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.setPointerCapture = () => {};
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

beforeEach(() => {
  vi.clearAllMocks();
  members = [member("u-olga", "olga@example.com"), member("u-bea", "bea@example.com")];
  editScope = "own";
  signIn("u-olga");
});

describe("the transfer ownership dialog", () => {
  it("offers everyone but the owner, then hands it over keeping the owner as an editor", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({});
    const onOpenChange = vi.fn();
    renderWith(
      <TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={onOpenChange} />,
    );

    await userEvent.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("option", { name: "olga@example.com" })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: "bea@example.com" }));
    expect(screen.getByRole("checkbox", { name: "Keep my access as an editor" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByText(/bea@example.com owns this agent from now on/)).toBeInTheDocument();
    expect(screen.getByText(/only they or an Owner or Admin can hand it back/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(apiClient.put).toHaveBeenCalledWith("/agents/a1/owner", {
      user_id: "u-bea",
      keep_previous_owner: true,
    });
    expect(toastSuccess).toHaveBeenCalledWith("bea@example.com owns it now.", {
      action: undefined,
    });
  });

  it("lets an admin drop the previous owner's access and undo the change", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({});
    editScope = "all";
    signIn("u-admin");
    renderWith(<TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={vi.fn()} />);

    await userEvent.click(
      screen.getByRole("checkbox", { name: "Keep olga@example.com as an editor" }),
    );
    await pickAndContinue("bea@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    expect(apiClient.put).toHaveBeenCalledWith("/agents/a1/owner", {
      user_id: "u-bea",
      keep_previous_owner: false,
    });
    const { action } = toastSuccess.mock.calls[0]![1] as { action: { onClick: () => void } };
    action.onClick();
    await waitFor(() => expect(apiClient.put).toHaveBeenCalledTimes(2));
    expect(apiClient.put).toHaveBeenLastCalledWith("/agents/a1/owner", {
      user_id: "u-olga",
      keep_previous_owner: false,
    });
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenLastCalledWith("Handed back to its previous owner."),
    );
  });

  it("says so when handing it back fails, and offers an owner-less row no Undo", async () => {
    vi.mocked(apiClient.put)
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new Error("The previous owner has left."));
    editScope = "all";
    signIn("u-admin");
    const { unmount } = renderWith(
      <TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={vi.fn()} />,
    );
    await pickAndContinue("bea@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
    const { action } = toastSuccess.mock.calls[0]![1] as { action: { onClick: () => void } };
    action.onClick();
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("The previous owner has left."));
    unmount();

    vi.mocked(apiClient.put).mockResolvedValue({});
    toastSuccess.mockClear();
    renderWith(<TransferOwnerDialog target={AGENT} ownerId={null} open onOpenChange={vi.fn()} />);
    await pickAndContinue("olga@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith("olga@example.com owns it now.", {
        action: undefined,
      }),
    );
  });

  it("offers no keep choice for a routine, says what it costs, and that Undo keeps a pause", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({});
    editScope = "all";
    signIn("u-admin");
    renderWith(
      <TransferOwnerDialog target={ROUTINE} ownerId="u-olga" open onOpenChange={vi.fn()} />,
    );

    expect(screen.queryByRole("checkbox")).toBeNull();
    await pickAndContinue("bea@example.com");
    expect(
      screen.getByText(/let a tool run without asking, .* pauses until bea@example.com reviews/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));
    await waitFor(() =>
      expect(apiClient.put).toHaveBeenCalledWith("/agents/a1/triggers/t1/owner", {
        user_id: "u-bea",
      }),
    );
    const { action } = toastSuccess.mock.calls[0]![1] as { action: { onClick: () => void } };
    action.onClick();
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenLastCalledWith(
        "Handed back to its previous owner. If handing it over paused it, it stays paused until its owner reviews it again.",
      ),
    );
  });

  it("does not warn an owner who may hand over anybody's that they can't take it back", async () => {
    editScope = "all";
    renderWith(<TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={vi.fn()} />);
    await pickAndContinue("bea@example.com");
    expect(screen.queryByText(/can hand it back/)).toBeNull();
  });

  it("offers no keep choice when the owner has left", () => {
    useAuthStore.setState({ user: null });
    renderWith(<TransferOwnerDialog target={AGENT} ownerId="u-gone" open onOpenChange={vi.fn()} />);
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("shows the server's refusal of a member under the picker, until another is picked", async () => {
    vi.mocked(apiClient.put).mockRejectedValue(
      new ApiError(400, "Refused", {
        error: {
          code: "validation_error",
          message: "Refused",
          details: {
            fields: [{ field: "user_id", message: "Their role can't manage this kind of thing." }],
          },
        },
      }),
    );
    const onOpenChange = vi.fn();
    renderWith(
      <TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={onOpenChange} />,
    );

    await pickAndContinue("bea@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Their role can't manage");
    expect(onOpenChange).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("combobox"));
    await userEvent.click(await screen.findByRole("option", { name: "bea@example.com" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows a refusal that names no member as it is", async () => {
    vi.mocked(apiClient.put).mockRejectedValue(
      new Error("Only its owner can change who owns this."),
    );
    renderWith(<TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={vi.fn()} />);
    await pickAndContinue("bea@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only its owner can change");
  });

  it("goes back to the picker, and resets when cancelled", async () => {
    const onOpenChange = vi.fn();
    renderWith(
      <TransferOwnerDialog target={AGENT} ownerId="u-olga" open onOpenChange={onOpenChange} />,
    );
    await pickAndContinue("bea@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("combobox")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});

describe("the transfer ownership button", () => {
  it("is offered to the owner, and to a caller who may hand over anybody's", async () => {
    renderWith(<TransferOwnerButton target={ROUTINE} ownerId="u-olga" />);
    await userEvent.click(screen.getByRole("button", { name: "Transfer ownership" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("is not offered to someone signed out", () => {
    useAuthStore.setState({ user: null });
    renderWith(<TransferOwnerButton target={ROUTINE} ownerId={null} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("is not offered to someone else's editor, nor while impersonating", () => {
    signIn("u-bea");
    const { unmount } = renderWith(<TransferOwnerButton target={ROUTINE} ownerId="u-olga" />);
    expect(screen.queryByRole("button")).toBeNull();
    unmount();

    editScope = "all";
    signIn("u-olga", true);
    renderWith(<TransferOwnerButton target={ROUTINE} ownerId="u-olga" />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
