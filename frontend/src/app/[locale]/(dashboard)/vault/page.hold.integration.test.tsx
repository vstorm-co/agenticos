import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { useEffect, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { ApiError } from "@/lib/api-error";
import { saveDropboxDraft, takeDropboxDraft } from "@/lib/dropbox-draft";
import { useAuthStore, useOrgStore } from "@/stores";
import {
  DROPBOX_DRAFT_REFERENCE as DRAFT_KEY,
  setupDropboxDraftStorage,
} from "@/test-utils/dropbox-draft";
import type { User } from "@/types";
import { Perm } from "@/types/permissions";
import type { SecretKindInfo } from "@/types/secrets";
import VaultPage from "./page";

/**
 * The Vault page with its real Add dialog and its real hold: what happens to the dialog
 * when a Dropbox grant comes back, and when the grant is let go of while it is open.
 */

const HELD = {
  name: "Team Dropbox",
  description: "Shared folders",
  visibility: "private",
  app_key: "abcdefghij12345",
  hold_id: "i".repeat(22),
  expires_at: "2026-11-30T12:15:00Z",
};

const DROPBOX_APP: SecretKindInfo = {
  kind: "dropbox_app",
  name: "Dropbox app",
  description: "A Dropbox app.",
  json_schema: {
    type: "object",
    properties: {
      kind: { const: "dropbox_app", type: "string" },
      app_key: { type: "string", title: "App key" },
      app_secret: { type: "string", format: "password", title: "App secret" },
      refresh_token: { type: "string", format: "password", title: "Refresh token" },
    },
    required: ["app_key", "app_secret", "refresh_token"],
  },
};

const PURPOSES = [
  {
    id: "dropbox",
    label: "Dropbox",
    category: "other",
    kind: "dropbox_app",
    help_url: null,
    description: "A Dropbox app.",
    icon: "",
  },
  {
    id: "tavily",
    label: "Tavily",
    category: "search",
    kind: "api_key",
    help_url: null,
    description: "Web search.",
    icon: "",
  },
];

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
// A cold return from Dropbox: the purposes catalog is still being fetched when the
// dialog opens, and arrives a moment later.
const catalog = vi.hoisted(() => ({ late: false }));

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: api.get, post: api.post } };
});
vi.mock("@/hooks", async () => {
  const actual = await vi.importActual<typeof import("@/hooks")>("@/hooks");
  return {
    ...actual,
    usePermissions: () => ({
      can: (permission: string) => permission === Perm.secretsCreate,
    }),
    useMcpOAuthOutcome: () => {},
    useSecretPurposes: function useLatePurposes() {
      const [purposes, setPurposes] = useState(catalog.late ? [] : PURPOSES);
      useEffect(() => {
        if (purposes.length > 0) return;
        const timer = setTimeout(() => setPurposes(PURPOSES), 20);
        return () => clearTimeout(timer);
      }, [purposes]);
      return { purposes };
    },
    useSecrets: () => ({
      secrets: [],
      kinds: [DROPBOX_APP],
      isLoading: false,
      listError: null,
      refetch: vi.fn(),
      create: { mutateAsync: vi.fn(), isPending: false },
      rotate: { mutateAsync: vi.fn(), isPending: false },
      remove: { mutate: vi.fn() },
    }),
  };
});
vi.mock("@/hooks/use-connected-accounts", () => ({
  useConnectedAccounts: () => ({
    accounts: [],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    isConnecting: false,
    connect: vi.fn(),
    disconnect: vi.fn(),
  }),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  usePathname: () => "/en/vault",
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function expired() {
  return new ApiError(400, "expired", {
    error: { code: "BAD_REQUEST", message: "expired", details: { code: "expired" } },
  });
}

setupDropboxDraftStorage();

async function arriveWithAGrant() {
  window.history.replaceState({}, "", "/vault?dropbox=held");
  render(<VaultPage />, { wrapper });
  await screen.findByText("Authorized with Dropbox");
}

beforeEach(() => {
  vi.clearAllMocks();
  catalog.late = false;
  api.get.mockImplementation(async (path: string) =>
    path === "/secrets/dropbox/held"
      ? HELD
      : path === "/secrets/dropbox/redirect-uri"
        ? { redirect_uri: "https://x.example/cb", accepted_by_dropbox: true }
        : { items: [], total: 0 },
  );
  api.post.mockResolvedValue(undefined);
});

const DRAFT = {
  name: "Team Dropbox",
  description: "Shared folders",
  visibility: "private" as const,
  app_key: "abcdefghij12345",
};
const OWNER = { userId: "user-1", orgId: "org-1" };

function signIn() {
  useAuthStore.setState({ user: { id: OWNER.userId, email: "a@example.com" } as User });
  useOrgStore.setState({ activeOrgId: OWNER.orgId });
}

function arriveFailed(outcome: string, query = "&flow=create") {
  window.history.replaceState({}, "", `/vault?dropbox=${outcome}${query}`);
  render(<VaultPage />, { wrapper });
}

describe("a failed authorization of a new credential", () => {
  beforeEach(async () => {
    signIn();
    await saveDropboxDraft(DRAFT, OWNER);
  });

  it("does not restore a draft another organization kept", async () => {
    useOrgStore.setState({ activeOrgId: "org-2" });

    arriveFailed("refused");

    expect(await screen.findByRole("alert")).toHaveTextContent(/retype the app secret/);
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Dropbox");
  });

  it.each([
    ["refused", /Check the app key and retype the app secret/],
    ["declined", /was cancelled/],
    ["expired", /expired or was already used/],
    ["unreachable", /could not be reached/],
    ["failed", /failed/],
    ["no_refresh_token", /no refresh token/],
  ])("reopens the dialog on Dropbox, as it was, with the reason: %s", async (outcome, reason) => {
    arriveFailed(outcome);

    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Team Dropbox");
    expect(screen.getByLabelText(/App key/, { selector: "input" })).toHaveValue("abcdefghij12345");
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
    expect(window.location.search).toBe("");
  });

  it("leaves the app secret empty, and focused to be typed again", async () => {
    arriveFailed("refused");
    await screen.findByRole("alert");

    const secret = screen.getByLabelText(/App secret/, { selector: "input" });

    expect(secret).toHaveValue("");
    await waitFor(() => expect(secret).toHaveFocus());
  });

  it("focuses the app secret once it mounts, when the catalog arrives after the dialog", async () => {
    catalog.late = true;

    arriveFailed("refused");

    const secret = await screen.findByLabelText(/App secret/, { selector: "input" });
    await waitFor(() => expect(secret).toHaveFocus());
  });

  it("puts focus inside the dialog when another key is added after cancelling", async () => {
    arriveFailed("refused");
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    await userEvent.click(screen.getByRole("button", { name: "Add key" }));

    const dialog = await screen.findByRole("dialog");
    expect(screen.queryByRole("alert")).toBeNull();
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
  });

  it("uses the draft once, so nothing lingers in the tab", async () => {
    arriveFailed("refused");
    await screen.findByRole("alert");

    expect(window.sessionStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("clears the reason when a field is edited, and offers Authorize once the secret is valid", async () => {
    arriveFailed("refused");
    await screen.findByRole("alert");
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeDisabled();

    await userEvent.type(
      screen.getByLabelText(/App secret/, { selector: "input" }),
      "a-new-secret",
    );

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeEnabled();
  });

  it("opens the dialog empty, with the reason, when nothing was kept", async () => {
    window.sessionStorage.clear();

    arriveFailed("declined");

    expect(await screen.findByRole("alert")).toHaveTextContent(/was cancelled/);
    // The service's own name, as any new Dropbox key starts.
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Dropbox");
  });

  it("still reopens the dialog when the browser refuses storage", async () => {
    const real = Object.getOwnPropertyDescriptor(window, "sessionStorage");
    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      get() {
        throw new DOMException("denied", "SecurityError");
      },
    });
    try {
      arriveFailed("refused");

      expect(await screen.findByRole("alert")).toHaveTextContent(/retype the app secret/);
      expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Dropbox");
    } finally {
      if (real) Object.defineProperty(window, "sessionStorage", real);
    }
  });

  it("keeps the toast, and opens no dialog, for a failed renewal", async () => {
    arriveFailed("refused", "");

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(window.sessionStorage.getItem(DRAFT_KEY)).not.toBeNull();
  });

  it("forgets the draft when the reopened dialog is cancelled", async () => {
    arriveFailed("refused");
    await screen.findByRole("alert");
    await saveDropboxDraft(DRAFT, OWNER);

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(window.sessionStorage.getItem(DRAFT_KEY)).toBeNull();
  });
});

describe("leaving for Dropbox", () => {
  const assign = vi.fn();
  const realLocation = Object.getOwnPropertyDescriptor(window, "location");

  beforeEach(() => {
    signIn();
    window.history.replaceState({}, "", "/vault");
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...window.location, pathname: "/vault", search: "", assign },
    });
  });

  afterEach(() => {
    if (realLocation) Object.defineProperty(window, "location", realLocation);
  });

  it("keeps a reference to the encrypted draft before leaving for Dropbox", async () => {
    api.post.mockResolvedValue({
      authorization_url: "https://www.dropbox.com/oauth2/authorize?x=1",
    });
    render(<VaultPage />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Add key" }));
    await userEvent.click(screen.getByRole("button", { name: /Something else/ }));
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), {
      target: { value: "Team Dropbox" },
    });
    await userEvent.type(
      screen.getByLabelText(/App key/, { selector: "input" }),
      "abcdefghij12345",
    );
    await userEvent.type(
      screen.getByLabelText(/App secret/, { selector: "input" }),
      "app-secret-value",
    );

    await userEvent.click(screen.getByRole("button", { name: "Authorize with Dropbox" }));

    await waitFor(() => expect(assign).toHaveBeenCalled());
    const stored = window.sessionStorage.getItem(DRAFT_KEY) ?? "";
    expect(stored).toMatch(/^[a-f0-9-]{36}$/);
    expect(stored).not.toContain("app-secret-value");
    expect(await takeDropboxDraft(OWNER)).toMatchObject({
      name: "Team Dropbox",
      app_key: "abcdefghij12345",
    });
  });
});

describe("a Dropbox grant coming back to the Vault", () => {
  it("opens the Add dialog on Dropbox, filled in, and strips the URL", async () => {
    await arriveWithAGrant();

    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Team Dropbox");
    expect(screen.getByLabelText("App key")).toHaveValue("abcdefghij12345");
    expect(window.location.search).toBe("");
  });

  it("saves with the hold's own id, then closes", async () => {
    await arriveWithAGrant();
    api.post.mockResolvedValue({ name: "Team Dropbox", hint: "2345" });

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith("/secrets/dropbox/held", {
        name: "Team Dropbox",
        description: "Shared folders",
        visibility: "private",
        hold_id: "i".repeat(22),
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("stays open with what was typed when the hold has expired, ready to authorize again", async () => {
    await arriveWithAGrant();
    await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Renamed");
    api.post.mockRejectedValue(expired());

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    await waitFor(() => expect(screen.queryByText("Authorized with Dropbox")).toBeNull());
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/expired or was already used/));
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Renamed");
    expect(screen.getByRole("button", { name: "Authorize with Dropbox" })).toBeVisible();
  });

  it("stays open, on the new family, when the person picks another one", async () => {
    await arriveWithAGrant();

    await userEvent.click(screen.getByRole("button", { name: /Web search/ }));

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith("/secrets/dropbox/held/discard", {
        hold_id: HELD.hold_id,
      }),
    );
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.queryByText("Authorized with Dropbox")).toBeNull();
  });

  it("discards the grant on cancel, and the next Add starts plain", async () => {
    await arriveWithAGrant();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith("/secrets/dropbox/held/discard", {
        hold_id: HELD.hold_id,
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Add key" }));
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(screen.queryByText("Authorized with Dropbox")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("");
  });

  it("does not open the dialog when the grant is gone, and says so", async () => {
    api.get.mockImplementation(async (path: string) => {
      if (path === "/secrets/dropbox/held") throw new ApiError(404, "Not found");
      return { items: [], total: 0 };
    });
    window.history.replaceState({}, "", "/vault?dropbox=held");

    render(<VaultPage />, { wrapper });

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/expired or was already used/),
      ),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
