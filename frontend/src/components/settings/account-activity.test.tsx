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
  useMemberAccountActivity: (organizationId: string) => members(organizationId),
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
  async function openActivity() {
    await userEvent.click(screen.getByRole("button", { name: "Members' account activity" }));
  }

  it("only reads the activity after expanding, and names who it happened to", async () => {
    members.mockReturnValue({ isError: false, data: { items: [REVOKED], total: 1 } });

    render(<MemberAccountActivitySection organizationId="o1" />);

    expect(members).not.toHaveBeenCalled();
    expect(screen.queryByRole("list")).toBeNull();
    await openActivity();

    expect(members).toHaveBeenCalledWith("o1");
    expect(screen.getByText("ada@acme.com")).toBeVisible();

    await openActivity();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("shows nothing while it loads", async () => {
    members.mockReturnValue({ isError: false, data: undefined });

    render(<MemberAccountActivitySection organizationId="o1" />);
    await openActivity();

    expect(screen.queryByRole("list")).toBeNull();
  });

  it("says so when it cannot load", async () => {
    members.mockReturnValue({ isError: true, data: undefined });

    render(<MemberAccountActivitySection organizationId="o1" />);
    await openActivity();

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load the activity.");
  });
});
