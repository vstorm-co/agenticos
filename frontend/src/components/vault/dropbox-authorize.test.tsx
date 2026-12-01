import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { DropboxAuthorize } from "./dropbox-authorize";
import { ApiError } from "@/lib/api-error";
import { useAuthStore, useOrgStore } from "@/stores";
import type { User } from "@/types";
import { Perm, type Permission } from "@/types/permissions";

const state = vi.hoisted(() => ({
  permissions: [] as Permission[],
  redirect: null as { redirect_uri: string; accepted_by_dropbox: boolean } | null,
  start: vi.fn(),
  isPending: false,
  copy: vi.fn(),
  copied: false,
}));

vi.mock("@/hooks", () => ({
  usePermissions: () => ({
    can: (permission: Permission) => state.permissions.includes(permission),
  }),
  useCopyToClipboard: () => ({ copy: state.copy, copied: state.copied }),
}));
vi.mock("@/hooks/use-dropbox-authorize", () => ({
  useDropboxAuthorize: () => ({
    redirect: state.redirect,
    start: { mutate: state.start, isPending: state.isPending },
  }),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

const FIELDS = {
  app_key: "abcdefghij12345",
  app_secret: "app-secret-value",
  name: "Dropbox",
  description: null,
  visibility: "org" as const,
};

beforeEach(() => {
  vi.clearAllMocks();
  state.permissions = [Perm.secretsEdit];
  state.redirect = {
    redirect_uri: "https://agenticos.example.com/api/secrets/dropbox/callback",
    accepted_by_dropbox: true,
  };
  state.isPending = false;
  state.copied = false;
});

describe("authorizing a new Dropbox credential", () => {
  it("shows the address to register on the app and copies it", async () => {
    render(<DropboxAuthorize fields={FIELDS} />);

    expect(screen.getByLabelText("Redirect URI")).toHaveValue(
      "https://agenticos.example.com/api/secrets/dropbox/callback",
    );
    await userEvent.click(screen.getByRole("button", { name: "Copy redirect URI" }));

    expect(state.copy).toHaveBeenCalledWith(
      "https://agenticos.example.com/api/secrets/dropbox/callback",
    );
  });

  it("warns when Dropbox will not take the address", () => {
    state.redirect = {
      redirect_uri: "http://example.com/api/secrets/dropbox/callback",
      accepted_by_dropbox: false,
    };
    render(<DropboxAuthorize fields={FIELDS} />);

    expect(screen.getByRole("alert")).toHaveTextContent(/only for localhost/);
  });

  it("does not warn about an address Dropbox takes", () => {
    render(<DropboxAuthorize fields={FIELDS} />);

    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("waits for the address to load before showing it", () => {
    state.redirect = null;
    render(<DropboxAuthorize fields={FIELDS} />);

    expect(screen.queryByLabelText("Redirect URI")).toBeNull();
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeEnabled();
  });

  it("starts with the fields typed, the name trimmed by the caller", async () => {
    render(<DropboxAuthorize fields={FIELDS} />);

    await userEvent.click(screen.getByRole("button", { name: "Authorize with Dropbox" }));

    expect(state.start).toHaveBeenCalledWith(FIELDS, expect.any(Object));
  });

  it.each([
    ["no app key", { app_key: "" }],
    ["an app key with a space", { app_key: "abc def" }],
    ["a short app secret", { app_secret: "short" }],
    ["no name", { name: "  " }],
  ])("cannot start with %s", (_label, override) => {
    render(<DropboxAuthorize fields={{ ...FIELDS, ...override }} />);

    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeDisabled();
  });

  it("says what is missing while the button is disabled, and not once it is ready", () => {
    const { rerender } = render(<DropboxAuthorize fields={{ ...FIELDS, app_secret: "" }} />);
    expect(screen.getByText("Enter the app key, the app secret and a name first.")).toBeVisible();

    rerender(<DropboxAuthorize fields={FIELDS} />);
    expect(screen.queryByText("Enter the app key, the app secret and a name first.")).toBeNull();
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeEnabled();
  });

  it("cannot start while the dialog is busy", () => {
    render(<DropboxAuthorize fields={FIELDS} disabled />);

    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeDisabled();
  });

  it("says why a start was refused", async () => {
    state.start.mockImplementation((_fields, options: { onError: (error: unknown) => void }) =>
      options.onError(new ApiError(409, "A secret named Dropbox already exists")),
    );
    render(<DropboxAuthorize fields={FIELDS} />);

    await userEvent.click(screen.getByRole("button", { name: "Authorize with Dropbox" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("shows why the last authorization failed, as an alert, and tells the dialog when a new try starts", async () => {
    const onStart = vi.fn();
    render(<DropboxAuthorize fields={FIELDS} error="Dropbox refused it." onStart={onStart} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Dropbox refused it.");
    await userEvent.click(screen.getByRole("button", { name: "Authorize with Dropbox" }));

    expect(onStart).toHaveBeenCalledTimes(1);
  });

  it("keeps the non-secret fields in the tab when it leaves, under who typed them, and never the app secret", async () => {
    window.sessionStorage.clear();
    useAuthStore.setState({ user: { id: "user-1", email: "a@example.com" } as User });
    useOrgStore.setState({ activeOrgId: "org-1" });
    render(<DropboxAuthorize fields={FIELDS} />);

    await userEvent.click(screen.getByRole("button", { name: "Authorize with Dropbox" }));

    const stored = window.sessionStorage.getItem("agenticos.dropbox.draft") ?? "";
    expect(JSON.parse(stored)).toEqual({
      name: "Dropbox",
      description: null,
      visibility: "org",
      app_key: "abcdefghij12345",
      owner: "user-1:org-1",
    });
    expect(stored).not.toContain("app-secret-value");
  });

  it("is hidden from anyone who cannot add a credential", () => {
    state.permissions = [];
    const { container } = render(<DropboxAuthorize fields={FIELDS} />);

    expect(container).toBeEmptyDOMElement();
  });
});
