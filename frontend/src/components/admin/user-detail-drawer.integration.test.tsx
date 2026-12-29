import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UserDetailDrawer } from "./user-detail-drawer";
import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { AdminUser } from "@/types";

/**
 * The one screen where a deployment admin decides something about a person.
 *
 * It used to show four facts - the id, the email, the name already in the table
 * and a join date - and none of them answered the question being asked (#942).
 * What is pinned here is that each new block says which of three things
 * happened: reading, read, or could not be read. An admin acting on "in no
 * organizations" when the truth was "the request failed" is acting on nothing.
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { put: vi.fn(), get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const USER: AdminUser = {
  id: "u-1",
  email: "ada@example.com",
  full_name: "Ada Lovelace",
  is_active: true,
  is_app_admin: false,
  conversation_count: 3,
  created_at: "2026-07-01T00:00:00Z",
};

const DETAIL = {
  memberships: [
    {
      organization_id: "o-1",
      name: "Acme",
      slug: "acme",
      is_personal: false,
      role: "builder",
    },
  ],
  last_seen_at: "2026-08-20T09:00:00Z",
  active_sessions: 2,
  newest_session_at: "2026-08-19T09:00:00Z",
};

function serve(detail: unknown = DETAIL, conversations: unknown[] = []) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.includes("/detail")) {
      if (detail instanceof Error) throw detail;
      return detail;
    }
    return { items: conversations };
  });
}

function mount(
  user: AdminUser = USER,
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return render(
    <UserDetailDrawer
      user={user}
      open
      onOpenChange={openChange}
      onUpdate={update}
      onAccessChanged={accessChanged}
      onDelete={vi.fn()}
      onImpersonate={impersonate}
      onEmailConfirmation={emailConfirmation}
    />,
    { wrapper },
  );
}

const accessChanged = vi.fn();
const update = vi.fn();
const openChange = vi.fn();
const impersonate = vi.fn();
const emailConfirmation = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: null });
  serve();
});

describe("what the drawer answers", () => {
  it("names each organization and the role in it", async () => {
    // The answer it exists to give, and the one entirely absent before.
    mount();

    const membership = await screen.findByText("Acme");
    expect(membership.closest("li")).toHaveTextContent("builder");
  });

  it("links an organization to its admin detail page", async () => {
    // The destination an app admin can open without belonging to the tenant -
    // a dedicated app-admin read, not an `/orgs/{id}` bypass (#1245).
    mount();

    const link = await screen.findByRole("link", { name: /Acme/ });
    expect(link).toHaveAttribute("href", "/admin/organizations/o-1");
  });

  it("does not claim a sign-in history the request failed to fetch", async () => {
    // "Never signed in" is a claim about the account, and the read that would
    // have supported it did not answer.
    serve(new Error("Backend unavailable"));
    mount();

    await waitFor(() => expect(screen.getAllByText("Backend unavailable")).toHaveLength(2));
    expect(screen.queryByText("Never signed in")).toBeNull();
  });

  it("says an account has never signed in rather than leaving it blank", async () => {
    // Not the same as dormant, and it is the field an admin looks for first.
    serve({ ...DETAIL, last_seen_at: null, active_sessions: 0, newest_session_at: null });
    mount();

    expect(await screen.findByText("Never signed in")).toBeVisible();
    expect(screen.getByText(/No sessions open/)).toBeVisible();
  });

  it("keeps a failed read and an empty one apart", async () => {
    // The distinction the whole block exists for. A refusal shows what was
    // refused; "in no organizations" is a fact, and an admin acting on it when
    // the request had failed is acting on nothing.
    serve(new Error("Backend unavailable"));
    mount();

    await waitFor(() => expect(screen.getAllByText("Backend unavailable")).toHaveLength(2));
    expect(screen.queryByText("In no organizations.")).toBeNull();
    expect(screen.queryByText(/sessions open/)).toBeNull();
  });

  it("says so when the person really is in no organization", async () => {
    serve({ ...DETAIL, memberships: [] });
    mount();

    expect(await screen.findByText("In no organizations.")).toBeVisible();
  });
});

describe("account actions", () => {
  it("asks before suspending, and names what happens", async () => {
    mount();
    await screen.findByText("Acme");
    expect(screen.queryByRole("button", { name: "Suspend" })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));
    expect(screen.getByText(/signed out immediately/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Suspend/ }));

    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/signed out immediately/)).toBeVisible();
    expect(update).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole("button", { name: "Suspend" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("u-1", { is_active: false }));
  });

  it.each([
    {
      admin: false,
      command: "agenticos cmd create-app-admin EMAIL",
      hint: /To grant deployment admin/,
    },
    {
      admin: true,
      command: "agenticos cmd create-app-admin EMAIL --revoke",
      hint: /To revoke deployment admin/,
    },
  ])(
    "shows CLI guidance for is_app_admin=$admin without offering a privilege change",
    async ({ admin, command, hint }) => {
      mount({ ...USER, is_app_admin: admin });
      await screen.findByText("Acme");
      expect(Boolean(screen.queryByText("Deployment admin"))).toBe(admin);
      await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));

      expect(screen.queryByRole("button", { name: /deployment admin/i })).toBeNull();
      expect(screen.getByText(hint)).toBeVisible();
      expect(screen.getByRole("code").textContent).toBe(command);
      expect(update).not.toHaveBeenCalled();
      expect(apiClient.patch).not.toHaveBeenCalled();
    },
  );

  it.each([false, true])(
    "confirms the actor's password and any enrolled factor (admin=%s)",
    async (admin) => {
      useAuthStore.setState({
        user: {
          id: "actor",
          is_app_admin: true,
          is_active: true,
          email: "actor@example.com",
          created_at: USER.created_at,
        },
      });
      vi.mocked(apiClient.get).mockImplementation(async (path) =>
        path === "/auth/mfa"
          ? { available: true, enabled: admin }
          : path.includes("/detail")
            ? DETAIL
            : { items: [] },
      );
      vi.mocked(apiClient.put)
        .mockRejectedValueOnce(new Error("Confirmation refused"))
        .mockImplementationOnce(async () =>
          serve({ ...DETAIL, active_sessions: 0, newest_session_at: null }),
        );
      const client = new QueryClient({ defaultOptions: { queries: { staleTime: 5 * 60 * 1000 } } });
      const drawer = mount({ ...USER, is_app_admin: admin }, client);
      expect(await screen.findByText(/2 sessions open/)).toBeVisible();
      await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));
      const name = admin ? "Revoke deployment admin access" : "Grant deployment admin access";
      await userEvent.click(await screen.findByRole("button", { name }));
      const dialog = within(screen.getByRole("dialog", { name }));
      expect(dialog.getByText(/ada@example.com/)).toBeVisible();
      const submit = () => dialog.getByRole("button", { name });
      await userEvent.click(submit());
      expect(apiClient.put).not.toHaveBeenCalled();
      for (const password of ["bad", "correct"]) {
        await userEvent.type(dialog.getByLabelText("Current password"), password);
        if (admin)
          await userEvent.type(
            dialog.getByLabelText("Authenticator code or recovery code"),
            "123456",
          );
        await userEvent.click(submit());
        if (password === "bad") {
          expect(await dialog.findByRole("alert")).toHaveTextContent("Confirmation refused");
          expect(dialog.getByLabelText("Current password")).toHaveValue("");
          expect(accessChanged).not.toHaveBeenCalled();
          expect(
            vi.mocked(apiClient.get).mock.calls.filter(([url]) => url.endsWith("/detail")),
          ).toHaveLength(1);
        }
      }
      expect(apiClient.put).toHaveBeenLastCalledWith("/admin/users/u-1/deployment-admin", {
        enabled: !admin,
        password: "correct",
        code: admin ? "123456" : null,
      });
      expect(accessChanged).toHaveBeenCalledOnce();
      expect(openChange).toHaveBeenCalledWith(false);
      expect(update).not.toHaveBeenCalled();

      drawer.unmount();
      mount({ ...USER, is_app_admin: !admin }, client);
      expect(await screen.findByText("No sessions open")).toBeVisible();
    },
  );

  it("does not ask before reactivating, which gives access back", async () => {
    // The recoverable direction. A confirmation on the button that undoes one
    // is a question about nothing.
    mount({ ...USER, is_active: false });
    await screen.findByText("Acme");
    await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));

    await userEvent.click(screen.getByRole("button", { name: /Reactivate/i }));

    await waitFor(() => expect(update).toHaveBeenCalledWith("u-1", { is_active: true }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});

describe("acting as the person", () => {
  it("starts from the drawer and puts nothing on the clipboard", async () => {
    // The browser's own session becomes the impersonation; the token used to
    // land in the operating system clipboard, where it outlived the tab (#1044).
    const writeText = vi.fn();
    Object.assign(navigator, { clipboard: { writeText } });
    impersonate.mockResolvedValue(true);
    mount();
    await screen.findByText("Acme");
    await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));

    await userEvent.click(screen.getByRole("button", { name: "Open as user" }));

    await waitFor(() => expect(impersonate).toHaveBeenCalledWith("u-1"));
    expect(writeText).not.toHaveBeenCalled();
    // The page under the sheet is about to be somebody else's.
    await waitFor(() => expect(openChange).toHaveBeenCalledWith(false));
  });

  it("stays open when the impersonation was refused", async () => {
    impersonate.mockResolvedValue(false);
    mount();
    await screen.findByText("Acme");
    await userEvent.click(screen.getByRole("tab", { name: "Account actions" }));

    await userEvent.click(screen.getByRole("button", { name: "Open as user" }));

    await waitFor(() => expect(impersonate).toHaveBeenCalledWith("u-1"));
    expect(openChange).not.toHaveBeenCalled();
  });
});

describe("whether the address is confirmed", () => {
  it("marks an unconfirmed address confirmed without asking", async () => {
    mount({ ...USER, email_verified_at: null });

    expect(screen.getByText("Not confirmed yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mark address confirmed" }));

    expect(emailConfirmation).toHaveBeenCalledWith("u-1", true);
  });

  it("asks before marking a confirmed address unconfirmed, and says what follows", async () => {
    mount({ ...USER, email_verified_at: "2026-07-02T10:00:00Z" });

    expect(screen.getByText(/^Confirmed /)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mark address unconfirmed" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Mark ada@example.com unconfirmed?");
    expect(dialog).toHaveTextContent(/first confirmation of the address/);
    expect(emailConfirmation).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole("button", { name: "Mark address unconfirmed" }));
    expect(emailConfirmation).toHaveBeenCalledWith("u-1", false);
  });

  it("says nothing about an address whose state the list did not carry", () => {
    mount();
    expect(screen.queryByRole("button", { name: /Mark address/ })).toBeNull();
  });
});
