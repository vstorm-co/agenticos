import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as renderBare, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { User } from "@/types";

import { InvitationAcceptCard } from "./invitation-accept-card";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  usePathname: () => "/invitations/link",
}));

const logout = vi.fn();
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ logout }) }));

const FLOW = "0123456789abcdef0123456789abcdef";
const ACME = { organization_name: "Acme", role: "builder" };

function render(ui: ReactElement) {
  return renderBare(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

/** A refusal in the backend's envelope, as the accept route passes it through. */
function refusal(status: number, code: string, details: Record<string, unknown> | null = null) {
  return new ApiError(status, "refused", { error: { code, message: "refused", details } });
}

/** A card that asks first, refused with `error`, after the click. */
async function refusedWith(error: unknown, props: { presentation?: "page" | "inline" } = {}) {
  const accept = vi.fn().mockRejectedValueOnce(error);
  render(<InvitationAcceptCard accept={accept} flow={FLOW} invitation={ACME} {...props} />);
  screen.getByRole("button", { name: "Accept invitation" }).click();
  await screen.findByRole("alert");
  return accept;
}

afterEach(() => {
  useOrgStore.setState({ activeOrgId: null });
  useAuthStore.setState({ user: null });
  vi.clearAllMocks();
});

describe("what the card says before anything happens", () => {
  it("shows a confirmation table with the organization, role and accept action", () => {
    render(<InvitationAcceptCard accept={vi.fn()} flow={FLOW} invitation={ACME} />);

    expect(screen.getByRole("heading", { name: "Team invitation" })).toBeVisible();
    const table = within(screen.getByRole("table"));
    expect(table.getByRole("columnheader", { name: "Organization" })).toBeInTheDocument();
    expect(table.getByRole("columnheader", { name: "Role" })).toBeInTheDocument();
    const row = within(table.getByRole("row", { name: /Acme/ }));
    expect(row.getByRole("cell", { name: /Builder/ })).toBeInTheDocument();
    expect(row.getByRole("button", { name: "Accept invitation" })).toBeEnabled();
  });

  it("names the organization and role in the inline card", () => {
    render(
      <InvitationAcceptCard accept={vi.fn()} flow={FLOW} invitation={ACME} presentation="inline" />,
    );

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const card = screen.getByRole("region", { name: "Team invitation" });
    expect(card).toHaveTextContent("Join Acme");
    expect(card).toHaveTextContent("Your role: Builder");
  });

  it("shows a custom invitation without changing capitalization", () => {
    render(
      <InvitationAcceptCard
        accept={vi.fn()}
        flow={FLOW}
        invitation={{ organization_name: "Acme", role: "custom", custom_role_name: "QA Lead" }}
      />,
    );

    expect(screen.getByRole("cell", { name: /QA Lead/ })).toBeInTheDocument();
  });

  it("shows a role it has no name for as the role itself", () => {
    render(
      <InvitationAcceptCard
        accept={vi.fn()}
        flow={FLOW}
        invitation={{ organization_name: "Acme", role: "auditor" }}
      />,
    );

    expect(screen.getByRole("cell", { name: /auditor/ })).toBeInTheDocument();
  });

  it("falls back to the plain invitation until the invitation is read", () => {
    render(<InvitationAcceptCard accept={vi.fn()} flow={FLOW} />);

    expect(screen.getByRole("heading", { name: "Team invitation" })).toBeVisible();
    expect(screen.getByText("You've been invited to join an organization.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Accept invitation" })).toBeEnabled();
  });

  it("joins on arrival without a button beside the words, when it is automatic", async () => {
    // The staged landing: the visitor signed in or up to join, so it says it is
    // joining rather than asking them to click a button it has disabled (#3730).
    const accept = vi.fn(() => new Promise<string>(() => {}));
    render(<InvitationAcceptCard accept={accept} flow={FLOW} invitation={ACME} automatic />);

    expect(screen.getByRole("status")).toHaveTextContent("Joining Acme…");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText(/click below/i)).not.toBeInTheDocument();
    await waitFor(() => expect(accept).toHaveBeenCalledTimes(1));
  });

  it("says it is joining even before the organization is known", () => {
    render(
      <InvitationAcceptCard accept={() => new Promise<string>(() => {})} flow={FLOW} automatic />,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Joining...");
  });
});

describe("a successful acceptance", () => {
  it("switches to the organization and opens onboarding, without promising another page", async () => {
    useOrgStore.setState({ activeOrgId: "org-personal" });
    render(<InvitationAcceptCard accept={async () => "org-acme"} flow={FLOW} invitation={ACME} />);

    screen.getByRole("button", { name: "Accept invitation" }).click();

    await screen.findByText("You joined the organization!");
    expect(useOrgStore.getState().activeOrgId).toBe("org-acme");
    expect(push).toHaveBeenCalledWith("/onboarding?welcome=1&entry=joined");
    expect(screen.queryByText(/redirecting/i)).not.toBeInTheDocument();
  });
});

describe("a refusal", () => {
  it("names both addresses for a wrong account, masked, and signs out back to the invitation", async () => {
    useAuthStore.setState({ user: { email: "kacper@personal.test" } as User });

    await refusedWith(
      refusal(403, "INVITATION_WRONG_ACCOUNT", { invited_email: "i***@acme.test" }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "It was sent to i***@acme.test, and you are signed in as kacper@personal.test.",
    );
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    screen.getByRole("button", { name: "Sign out and continue" }).click();
    expect(logout).toHaveBeenCalledWith(`/invitations/pending?flow=${FLOW}`);
  });

  it("names the domain a link is limited to", async () => {
    useAuthStore.setState({ user: { email: "kacper@personal.test" } as User });

    await refusedWith(refusal(403, "INVITATION_WRONG_ACCOUNT", { email_domain: "acme.test" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "It is for @acme.test addresses, and you are signed in as kacper@personal.test.",
    );
  });

  it("signs out to the sign-in page when there is no flow to return to", async () => {
    const accept = vi.fn().mockRejectedValueOnce(refusal(403, "INVITATION_WRONG_ACCOUNT"));
    render(<InvitationAcceptCard accept={accept} flow={null} automatic />);

    (await screen.findByRole("button", { name: "Sign out and continue" })).click();

    expect(logout).toHaveBeenCalledWith(undefined);
  });

  it("opens the organization a member is already in", async () => {
    await refusedWith(
      refusal(409, "INVITATION_ALREADY_MEMBER", {
        organization_id: "org-acme",
        organization_name: "Acme Corp",
      }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent("You are already in Acme Corp");
    screen.getByRole("button", { name: "Open Acme Corp" }).click();
    expect(useOrgStore.getState().activeOrgId).toBe("org-acme");
    expect(push).toHaveBeenCalledWith("/chat");
    expect(screen.queryByRole("button", { name: "Get started" })).not.toBeInTheDocument();
  });

  it("names the organization from the invitation when the refusal did not", async () => {
    await refusedWith(refusal(409, "INVITATION_ALREADY_MEMBER", { organization_id: "org-acme" }));

    expect(screen.getByRole("button", { name: "Open Acme" })).toBeInTheDocument();
  });

  it("opens the console for a member of an organization it cannot name", async () => {
    const accept = vi.fn().mockRejectedValueOnce(refusal(409, "INVITATION_ALREADY_MEMBER"));
    render(<InvitationAcceptCard accept={accept} flow={FLOW} />);
    screen.getByRole("button", { name: "Accept invitation" }).click();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You are already a member of this organization",
    );
    screen.getByRole("button", { name: "Open the organization" }).click();
    expect(push).toHaveBeenCalledWith("/chat");
    expect(useOrgStore.getState().activeOrgId).toBeNull();
  });

  it.each([
    ["INVITATION_EXPIRED", "This invitation has expired"],
    ["INVITATION_REVOKED", "This invitation was withdrawn"],
    ["INVITATION_ALREADY_USED", "This invitation has already been used"],
  ])("asks for a new link when %s, and offers no retry that cannot work", async (code, title) => {
    await refusedWith(refusal(400, code));

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(title);
    expect(alert).toHaveTextContent("Ask whoever invited you to send a new link.");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    screen.getByRole("button", { name: "Get started" }).click();
    expect(push).toHaveBeenCalledWith("/onboarding");
  });

  it("sends a lapsed staging back to the link", async () => {
    await refusedWith(new ApiError(404, "x", { code: "INVITATION_NOT_FOUND" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Open your invitation link again");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it.each([
    ["no free seat", refusal(402, "PAYMENT_REQUIRED"), "No free seats"],
    ["no answer", new TypeError("Failed to fetch"), "We could not reach the server"],
    ["an unexplained failure", new Error("odd"), "Failed to accept invitation"],
  ])("retries after %s, since the same request can still succeed", async (_, error, title) => {
    const accept = await refusedWith(error);
    expect(screen.getByRole("alert")).toHaveTextContent(title);
    accept.mockResolvedValueOnce("org-acme");

    screen.getByRole("button", { name: "Try again" }).click();

    await screen.findByText("You joined the organization!");
    expect(accept).toHaveBeenCalledTimes(2);
  });

  it("keeps an inline refusal to its own way forward, with no onboarding link", async () => {
    await refusedWith(new ApiError(503, "down"), { presentation: "inline" });

    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([
      "Try again",
    ]);
  });
});
