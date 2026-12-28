import { toast } from "sonner";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { apiClient } from "@/lib/api-client";
import { ReceivedInvitations } from "./received-invitations";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { BUILT_IN_BRANDING } from "@/lib/branding";
import type { ReceivedInvitation } from "@/hooks/use-received-invitations";

const env = vi.hoisted(() => ({
  auth: {
    isAuthenticated: true,
    user: { id: "person", email: "person@example.com", email_verified: true } as {
      id: string;
      email?: string;
      email_verified?: boolean;
    } | null,
  },
  path: "/chat",
  push: vi.fn(),
  setOrg: vi.fn(),
  items: [] as ReceivedInvitation[],
}));
vi.mock("@/components/ui/entity-avatar", () => ({
  EntityAvatar: ({
    imageSrc,
    hasImage,
    colorSlot,
  }: {
    imageSrc: string;
    hasImage: boolean;
    colorSlot: number | null;
  }) => (
    <span
      data-testid="organization-avatar"
      data-src={imageSrc}
      data-has-image={String(hasImage)}
      data-color={colorSlot}
    />
  ),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => env.path,
  useRouter: () => ({ push: env.push }),
}));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: Object.assign((select: (state: typeof env.auth) => unknown) => select(env.auth), {
    getState: () => env.auth,
  }),
}));
vi.mock("@/stores/org-store", () => ({
  useOrgStore: (select: (state: { setActiveOrgId: typeof env.setOrg }) => unknown) =>
    select({ setActiveOrgId: env.setOrg }),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

function mount(props: ComponentProps<typeof ReceivedInvitations> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <ReceivedInvitations {...props} />
    </QueryClientProvider>,
  );
  return { ...view, client };
}
beforeEach(() => {
  vi.resetAllMocks();
  // The reset also empties the global matchMedia stub, and the accept dialog's
  // touch check reads it on open.
  vi.mocked(window.matchMedia).mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
  env.path = "/chat";
  env.auth = {
    isAuthenticated: true,
    user: { id: "person", email: "person@example.com", email_verified: true },
  };
  env.items = [
    {
      id: "invite",
      organization_id: "company",
      organization_name: "Northwind",
      organization_has_avatar: true,
      organization_avatar_color: 3,
      role: "member",
      expires_at: "2026-12-01T00:00:00Z",
    },
  ];
  vi.mocked(apiClient.get).mockImplementation(async () => env.items);
  vi.mocked(apiClient.post).mockImplementation(async () => {
    env.items = [];
    return { organization_id: "company" };
  });
});
it("embeds received invitations in onboarding without a modal or automatic acceptance", async () => {
  env.path = "/onboarding";
  const accepted = vi.fn();
  mount({ presentation: "inline", onAccepted: accepted });
  expect(await screen.findByRole("region", { name: "Your team is waiting" })).toBeVisible();
  expect(screen.getByText("Northwind")).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invitations (1)" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Later" })).not.toBeInTheDocument();
  expect(apiClient.post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Join workspace" }));
  await waitFor(() => expect(accepted).toHaveBeenCalledWith("company"));
  expect(env.setOrg).toHaveBeenCalledWith("company");
  expect(env.push).not.toHaveBeenCalled();
});

it.each(["/onboarding", "/pl/onboarding"])(
  "leaves onboarding invitation UI to its inline owner: %s",
  (path) => {
    env.path = path;
    mount();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
  },
);

it("renders no inline section when the inbox has no invitations", async () => {
  env.items = [];
  const view = mount({ presentation: "inline" });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
  expect(view.container).toBeEmptyDOMElement();
});

it("shows addressed invitations after sign-in without any token or selected organization", async () => {
  mount();
  expect(await screen.findByRole("dialog", { name: "Your team is waiting" })).toBeVisible();
  expect(screen.getByText("Northwind")).toBeVisible();
  expect(screen.getByText("Your role: Member")).toBeVisible();
  expect(apiClient.get).toHaveBeenCalledWith("/invitations/received", {
    params: { skip: "0", limit: "50" },
  });
  expect(apiClient.post).not.toHaveBeenCalled();
});
it("accepts the chosen invitation and enters its organization's onboarding", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Join workspace" }));
  await waitFor(() => expect(env.push).toHaveBeenCalledWith("/onboarding?welcome=1&entry=joined"));
  expect(apiClient.post).toHaveBeenCalledWith("/invitations/received/invite/accept");
  expect(env.setOrg).toHaveBeenCalledWith("company");
});
it("lets the person postpone and reopen without accepting", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Later" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Invitations (1)" }));
  expect(screen.getByRole("dialog")).toBeVisible();
  expect(apiClient.post).not.toHaveBeenCalled();
});
it("keeps a failed acceptance explicit and does not switch workspace", async () => {
  vi.mocked(apiClient.post).mockRejectedValue(new Error("Expired"));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Join workspace" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not accept");
  expect(env.setOrg).not.toHaveBeenCalled();
  expect(env.push).not.toHaveBeenCalled();
});
it("offers all invitations and joins only the selected one", async () => {
  env.items.push({
    ...env.items[0]!,
    id: "second",
    organization_id: "other",
    organization_name: "Acme",
    organization_has_avatar: false,
    organization_avatar_color: null,
  });
  mount();
  const buttons = await screen.findAllByRole("button", { name: "Join workspace" });
  fireEvent.click(buttons[1]!);
  await waitFor(() =>
    expect(apiClient.post).toHaveBeenCalledWith("/invitations/received/second/accept"),
  );
});
it.each(["/login", "/pl/invitations/pending", "/shared/chat"])(
  "leaves explicit authentication/invitation/public paths alone: %s",
  (path) => {
    env.path = path;
    mount();
    expect(apiClient.get).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  },
);
it.each(["dialog", "inline"] as const)("does not query when signed out (%s)", (presentation) => {
  env.auth = { isAuthenticated: false, user: null };
  mount({ presentation });
  expect(apiClient.get).not.toHaveBeenCalled();
});
it("ignores a late acceptance after the account changes", async () => {
  let resolve: (value: { organization_id: string }) => void = () => {
    throw new Error("Not started");
  };
  vi.mocked(apiClient.post).mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Join workspace" }));
  await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
  expect(screen.getByRole("button", { name: "Joining…" })).toBeDisabled();
  env.auth = { isAuthenticated: true, user: { id: "different" } };
  await act(async () => resolve({ organization_id: "company" }));
  expect(env.setOrg).not.toHaveBeenCalled();
  expect(env.push).not.toHaveBeenCalled();
});

it("closes with the dialog control while keeping the invitation available", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Invitations (1)" })).toBeVisible();
  expect(apiClient.post).not.toHaveBeenCalled();
});

it("uses the invitation logo endpoint and the organization's fallback color", async () => {
  mount();
  const avatar = await screen.findByTestId("organization-avatar");
  expect(avatar).toHaveAttribute("data-src", "/api/invitations/received/invite/avatar");
  expect(avatar).toHaveAttribute("data-has-image", "true");
  expect(avatar).toHaveAttribute("data-color", "3");
});

it.each([false, undefined])(
  "does not nag a password or legacy session without mailbox proof: %s",
  (proof) => {
    env.auth.user = { id: "person", email: "admin@example.com", email_verified: proof };
    const view = mount();
    expect(screen.queryByRole("button", { name: "Check invitations" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByText("Northwind")).not.toBeInTheDocument();
    view.unmount();
    mount();
    expect(screen.queryByRole("button", { name: "Check invitations" })).not.toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
    expect(apiClient.post).not.toHaveBeenCalled();
  },
);

it("loads a second page so older invitations remain reachable", async () => {
  const first = Array.from({ length: 50 }, (_, i) => ({
    ...env.items[0]!,
    id: `invite-${i}`,
    organization_name: `Team ${i}`,
  }));
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce(first)
    .mockResolvedValueOnce([{ ...env.items[0]!, organization_name: "Older team" }]);
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Show more invitations" }));
  expect(await screen.findByText("Older team")).toBeVisible();
  expect(apiClient.get).toHaveBeenCalledWith("/invitations/received", {
    params: { skip: "50", limit: "50" },
  });
});

it("hides cached invitations when mailbox proof is lost and offers them when it returns", async () => {
  const view = mount();
  expect(await screen.findByText("Northwind")).toBeVisible();
  env.auth.user = { id: "person", email: "person@example.com", email_verified: false };
  view.rerender(
    <QueryClientProvider client={view.client}>
      <ReceivedInvitations />
    </QueryClientProvider>,
  );
  expect(screen.queryByText("Northwind")).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Check invitations" })).not.toBeInTheDocument();
  env.auth.user = { id: "person", email: "person@example.com", email_verified: true };
  view.rerender(
    <QueryClientProvider client={view.client}>
      <ReceivedInvitations />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Northwind")).toBeVisible();
  expect(apiClient.post).not.toHaveBeenCalled();
});

it("ignores a failed acceptance belonging to the account that just signed out", async () => {
  let reject: (reason: Error) => void = () => {
    throw new Error("Not started");
  };
  vi.mocked(apiClient.post).mockImplementation(
    () =>
      new Promise((_resolve, fail) => {
        reject = fail;
      }),
  );
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Join workspace" }));
  await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
  env.auth = { isAuthenticated: false, user: null };
  await act(async () => reject(new Error("Expired invitation")));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(toast.error).not.toHaveBeenCalled();
  expect(env.setOrg).not.toHaveBeenCalled();
  expect(env.push).not.toHaveBeenCalled();
});

describe("a session that has not proved its address", () => {
  beforeEach(() => {
    env.path = "/onboarding";
    window.history.replaceState(null, "", "/onboarding?step=join");
    env.auth = {
      isAuthenticated: true,
      user: { id: "person", email: "person@example.com", email_verified: false },
    };
  });

  it("offers the emailed proof where onboarding would list nothing", async () => {
    // A password proves nothing about mail, so the list stays closed to this session;
    // it used to be closed silently, and an invitee signed in with a password saw no
    // sign of the invitation waiting for them (#3730).
    mount({ presentation: "inline" });

    const section = screen.getByRole("region", { name: "Invitations sent to your email" });
    expect(section).toHaveTextContent("Invitations addressed to person@example.com appear here");
    expect(apiClient.get).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Email me a sign-in link" }));

    expect(
      await screen.findByText(/Check person@example.com for a sign-in link/),
    ).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledWith("/auth/magic-link/request", {
      email: "person@example.com",
      return_to: "/onboarding?step=join",
    });
    expect(screen.queryByRole("button", { name: "Email me a sign-in link" })).toBeNull();
  });

  it("holds the button while the link is on its way, so one click sends one email", async () => {
    vi.mocked(apiClient.post).mockReturnValueOnce(new Promise(() => {}));
    mount({ presentation: "inline" });

    fireEvent.click(screen.getByRole("button", { name: "Email me a sign-in link" }));

    expect(await screen.findByRole("button", { name: "Sending…" })).toBeDisabled();
  });

  it("says so when the link could not be sent, and lets them ask again", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("rate limited"));
    mount({ presentation: "inline" });

    fireEvent.click(screen.getByRole("button", { name: "Email me a sign-in link" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("We could not send the link.");
    expect(screen.getByRole("button", { name: "Email me a sign-in link" })).toBeEnabled();
  });

  it("offers nothing where email sign-in links are switched off", () => {
    const client = new QueryClient();
    const view = render(
      <QueryClientProvider client={client}>
        <BrandingProvider branding={{ ...BUILT_IN_BRANDING, passwordSignInEnabled: false }}>
          <ReceivedInvitations presentation="inline" />
        </BrandingProvider>
      </QueryClientProvider>,
    );

    expect(view.container).toBeEmptyDOMElement();
  });

  it("keeps the account-wide notice quiet rather than asking on every page", () => {
    env.path = "/chat";
    const view = mount();

    expect(view.container).toBeEmptyDOMElement();
  });
});

it("shows the offered custom role with its original spelling", async () => {
  env.items = env.items.map((row) => ({ ...row, role: "custom", custom_role_name: "QA Lead" }));
  mount();
  expect(await screen.findByText("Your role: QA Lead")).toBeVisible();
});
