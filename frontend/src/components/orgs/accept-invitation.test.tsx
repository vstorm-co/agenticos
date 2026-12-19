import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render as renderBare, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useOrgStore } from "@/stores/org-store";

import { AcceptInvitation } from "./accept-invitation";
import { registerHref } from "@/lib/invitation-links";
import type { StagingOutcome } from "@/lib/invitation-staging";

const push = vi.fn();
const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/invitations/link",
}));

const auth = { isAuthenticated: true };
vi.mock("@/hooks", () => ({ useAuth: () => auth }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ logout: vi.fn() }) }));

const stage = vi.fn();
const preview = vi.fn();
const acceptStaged = vi.fn();
vi.mock("@/lib/invitation-staging", () => ({
  stageInvitation: (token: string) => stage(token),
  previewStagedInvitation: (flow: string) => preview(flow),
  acceptStagedInvitation: (flow: string | null) => acceptStaged(flow),
}));

const TOKEN = "z6OPn2FNnpdtiNBBLB1Cn7WUgaGXGsYcdfrPADykQLg";
const FLOW = "0123456789abcdef0123456789abcdef";

/** The card refetches the organization list after an accept, so it needs a client. */
function render(ui: ReactElement) {
  const client = new QueryClient();
  return renderBare(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

afterEach(() => {
  useOrgStore.setState({ activeOrgId: null });
  vi.clearAllMocks();
  auth.isAuthenticated = true;
  stage.mockReset();
  preview.mockReset();
  acceptStaged.mockReset();
});

describe("somebody who is not signed in", () => {
  it("is navigated nowhere and stages nothing, so the guard's own redirect survives", async () => {
    // The whole bug in one assertion. This used to push `/login?redirect=…`, a
    // parameter name nothing reads, over the `?returnTo=` AuthGuard had just
    // written - and the invitation was gone by the time they reached a sign-up
    // form (#1495). The guard stages the token itself before it leaves.
    auth.isAuthenticated = false;

    render(<AcceptInvitation token={TOKEN} />);

    expect(push).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
    expect(stage).not.toHaveBeenCalled();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("is left on a login URL whose landing carries no token (#1414)", () => {
    // AuthGuard exchanges the token for an httpOnly handle and returns the invitee
    // to the credential-free `/invitations/pending`; the register link carries only
    // that landing on, never the token.
    const search = new URL("/login?returnTo=%2Finvitations%2Fpending", "https://example.test")
      .search;

    const href = registerHref(search);

    expect(href).toContain("returnTo=");
    expect(href).not.toContain(TOKEN);
  });
});

describe("somebody who is signed in", () => {
  it("names the organization and role, and joins only once they click", async () => {
    // A link anybody could have sent must not join a signed-in person on its own;
    // the card says where it leads and waits for them (#3730).
    stage.mockResolvedValue({ status: "staged", flow: FLOW });
    preview.mockResolvedValue({
      organization_name: "Acme",
      role: "member",
      email: "invitee@acme.test",
    });
    acceptStaged.mockResolvedValue("org-acme");
    useOrgStore.setState({ activeOrgId: "org-personal" });

    render(<AcceptInvitation token={TOKEN} />);

    const row = within(await screen.findByRole("row", { name: /Acme/ }));
    expect(row.getByRole("cell", { name: /Member/ })).toBeInTheDocument();
    expect(stage).toHaveBeenCalledWith(TOKEN);
    expect(acceptStaged).not.toHaveBeenCalled();

    row.getByRole("button", { name: "Accept invitation" }).click();

    await screen.findByText(/joined/i);
    expect(acceptStaged).toHaveBeenCalledWith(FLOW);
    // Where they were invited to work, not still their personal organization (#2156).
    expect(useOrgStore.getState().activeOrgId).toBe("org-acme");
    expect(push).toHaveBeenCalledWith("/onboarding?welcome=1&entry=joined");
  });

  it("disables the button while the accept is out, so one click is one accept", async () => {
    stage.mockResolvedValue({ status: "staged", flow: FLOW });
    preview.mockResolvedValue(null);
    let settle: (organizationId: string) => void = () => {};
    acceptStaged.mockReturnValue(new Promise<string>((resolve) => (settle = resolve)));

    render(<AcceptInvitation token={TOKEN} />);
    (await screen.findByRole("button", { name: /accept/i })).click();

    const joining = await screen.findByRole("button", { name: /joining/i });
    expect(joining).toBeDisabled();

    settle("org-acme");
    await waitFor(() => expect(acceptStaged).toHaveBeenCalledTimes(1));
  });

  it("asks for a new link when the link was refused, with no retry that cannot work", async () => {
    stage.mockResolvedValue({ status: "refused" });

    render(<AcceptInvitation token={TOKEN} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This invitation link can no longer be used",
    );
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    screen.getByRole("button", { name: "Get started" }).click();
    expect(push).toHaveBeenCalledWith("/onboarding");
  });

  it("offers to try again when the server could not be reached, and stages again", async () => {
    stage
      .mockResolvedValueOnce({ status: "unavailable" })
      .mockResolvedValueOnce({ status: "staged", flow: FLOW });
    preview.mockResolvedValue(null);

    render(<AcceptInvitation token={TOKEN} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("We could not reach the server");
    screen.getByRole("button", { name: "Try again" }).click();

    expect(await screen.findByRole("button", { name: "Accept invitation" })).toBeInTheDocument();
    expect(stage).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(preview).toHaveBeenCalledWith(FLOW));
  });

  it("drops a staging that answers after the page moved on", async () => {
    const late = Promise.withResolvers<StagingOutcome>();
    const lateFlow = "fedcba9876543210fedcba9876543210";
    stage.mockReturnValueOnce(late.promise);

    const { unmount } = render(<AcceptInvitation token={TOKEN} />);
    expect(stage).toHaveBeenCalledTimes(1);
    unmount();
    await act(async () => {
      late.resolve({ status: "staged", flow: lateFlow });
      await late.promise;
    });

    expect(preview).not.toHaveBeenCalledWith(lateFlow);
  });

  it("keeps the second invitation when the first token finishes staging last", async () => {
    const first = Promise.withResolvers<StagingOutcome>();
    const firstFlow = "11111111111111111111111111111111";
    const secondFlow = "22222222222222222222222222222222";
    stage
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce({ status: "staged", flow: secondFlow });
    preview.mockResolvedValue({ organization_name: "New team", role: "member", email: null });
    const { rerender } = render(<AcceptInvitation token={TOKEN} />);
    rerender(<AcceptInvitation token="second-invitation" />);
    await screen.findByRole("row", { name: /New team/ });

    await act(async () => {
      first.resolve({ status: "staged", flow: firstFlow });
      await first.promise;
    });

    expect(preview).toHaveBeenCalledWith(secondFlow);
    expect(preview).not.toHaveBeenCalledWith(firstFlow);
    expect(screen.getByRole("row", { name: /New team/ })).toBeInTheDocument();
  });
});
