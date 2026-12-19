import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  AccountActivityRows,
  MemberAccountActivitySection,
  SecurityActivitySection,
} from "./account-activity";
import type { AccountActivity } from "@/types/account-activity";

const mine = vi.fn();
const members = vi.fn();

vi.mock("@/hooks/use-account-activity", () => ({
  useSecurityActivity: () => mine(),
  useMemberAccountActivity: (organizationId: string, memberId?: string) =>
    members(organizationId, memberId),
}));

const SIGN_IN: AccountActivity = {
  id: "a1",
  user_id: "u1",
  user_email: "ada@acme.com",
  action: "session.signed_in",
  method: "sign_in_link",
  by_administrator: false,
  ip_address: "203.0.113.7",
  created_at: new Date().toISOString(),
};
const LINKED: AccountActivity = {
  ...SIGN_IN,
  id: "a2",
  action: "channel.account_linked",
  method: "telegram",
  by_administrator: true,
  ip_address: null,
};
const REVOKED: AccountActivity = {
  ...LINKED,
  id: "a3",
  action: "session.revoked_all",
  method: null,
};

beforeEach(() => vi.clearAllMocks());

describe("AccountActivityRows", () => {
  it("renders typed personal MCP creation and deletion events", () => {
    const items: AccountActivity[] = [
      { ...SIGN_IN, id: "created", action: "mcp_connection.created", method: null },
      { ...SIGN_IN, id: "deleted", action: "mcp_connection.deleted", method: null },
    ];
    render(<AccountActivityRows items={items} showPerson={false} />);

    expect(screen.getByText("Added a personal MCP connection")).toBeInTheDocument();
    expect(screen.getByText("Removed a personal MCP connection")).toBeInTheDocument();
  });

  it("says what happened, how, from where and whether an administrator did it", () => {
    render(<AccountActivityRows items={[SIGN_IN, LINKED, REVOKED]} showPerson={false} />);

    const [signIn, linked, revoked] = screen.getAllByRole("listitem");
    expect(within(signIn!).getByText("Signed in")).toBeInTheDocument();
    expect(within(signIn!).getByText("with a sign-in link")).toBeInTheDocument();
    expect(within(signIn!).getByText("203.0.113.7")).toBeInTheDocument();
    expect(within(signIn!).queryByText("by an administrator")).toBeNull();
    expect(within(linked!).getByText("Linked a chat account")).toBeInTheDocument();
    expect(within(linked!).getByText("telegram")).toBeInTheDocument();
    expect(within(linked!).getByText("by an administrator")).toBeInTheDocument();
    expect(within(revoked!).getByText("Signed out everywhere")).toBeInTheDocument();
    expect(screen.queryByText("ada@acme.com")).toBeNull();
  });

  it("names the person when the list covers several", () => {
    render(<AccountActivityRows items={[REVOKED]} showPerson />);

    expect(screen.getByText("ada@acme.com")).toBeInTheDocument();
  });

  it("folds repeats of one event into a row with a count and shows the latest five", async () => {
    const repeats = Array.from({ length: 12 }, (_, index) => ({ ...SIGN_IN, id: `s${index}` }));
    const others = Array.from({ length: 6 }, (_, index) => ({
      ...REVOKED,
      id: `r${index}`,
      // Alternating addresses keep each of these a run of its own.
      ip_address: index % 2 ? "198.51.100.1" : "198.51.100.2",
    }));
    render(<AccountActivityRows items={[...repeats, ...others]} showPerson={false} />);

    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByText("12 times in a row")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show all 7 entries" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(7);
    await userEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
  });

  it("says when nothing happened yet", () => {
    render(<AccountActivityRows items={[]} showPerson={false} />);

    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
  });
});

describe("SecurityActivitySection", () => {
  it("lists the person's own activity once it loads", () => {
    mine.mockReturnValue({ isError: false, data: { items: [SIGN_IN], total: 1 } });

    render(<SecurityActivitySection />);

    expect(screen.getByText("Recent security activity")).toBeInTheDocument();
    expect(screen.getByText("Signed in")).toBeInTheDocument();
  });

  it("shows nothing while it loads", () => {
    mine.mockReturnValue({ isError: false, data: undefined });

    render(<SecurityActivitySection />);

    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says so when it cannot load", () => {
    mine.mockReturnValue({ isError: true, data: undefined });

    render(<SecurityActivitySection />);

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load the activity.");
  });
});

describe("MemberAccountActivitySection", () => {
  it("names the member on the organization-wide activity tab", () => {
    members.mockReturnValue({ isError: false, data: { items: [REVOKED], total: 1 } });

    render(<MemberAccountActivitySection organizationId="o1" />);

    expect(members).toHaveBeenCalledWith("o1", undefined);
    expect(screen.getByText("ada@acme.com")).toBeVisible();
  });

  it("loads only the selected account inside the member's detail", () => {
    members.mockReturnValue({ isError: false, data: { items: [REVOKED], total: 1 } });

    render(<MemberAccountActivitySection organizationId="o1" memberId="u1" />);

    expect(members).toHaveBeenCalledWith("o1", "u1");
    expect(screen.getByRole("listitem")).toBeVisible();
    expect(screen.queryByText("ada@acme.com")).not.toBeInTheDocument();
  });

  it("shows nothing while it loads", () => {
    members.mockReturnValue({ isError: false, data: undefined });

    render(<MemberAccountActivitySection organizationId="o1" />);

    expect(screen.queryByRole("list")).toBeNull();
  });

  it("says so when it cannot load", () => {
    members.mockReturnValue({ isError: true, data: undefined });

    render(<MemberAccountActivitySection organizationId="o1" />);

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load the activity.");
  });
});
