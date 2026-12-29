import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { PeoplePresenceRead } from "@/hooks/use-presence";
import type { PersonPresence } from "@/lib/presence-api";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import type { OrganizationMember } from "@/types";
import { ReachableWidget } from "./reachable";

/**
 * Who in the organization can be reached now (#3902): how many are available,
 * how the rest are split between a meeting, Focus, Away and offline, and the
 * faces of the available ones. The reader is left out - they know where they are.
 */

const useMembersMock = vi.fn();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks", () => ({ useMembers: (...args: unknown[]) => useMembersMock(...args) }));
const presenceRead = vi.fn<(ids: string[]) => PeoplePresenceRead>();
vi.mock("@/hooks/use-presence", () => ({
  usePeoplePresenceRead: (ids: string[]) => presenceRead(ids),
}));

function member(userId: string, name: string | null): OrganizationMember {
  return {
    id: `m-${userId}`,
    organization_id: "org-1",
    user_id: userId,
    role: "member",
    is_app_admin: false,
    email: `${userId}@example.test`,
    full_name: name,
    avatar_url: null,
    avatar_color: null,
    joined_at: "2026-01-01T00:00:00Z",
    source: "manual",
  };
}

const MEMBERS = [
  member("me", "Kacper"),
  member("anna", "Anna"),
  member("ola", null),
  member("piotr", "Piotr"),
  member("zofia", "Zofia"),
  member("jan", "Jan"),
];
const PRESENCE: PersonPresence[] = [
  { user_id: "me", state: "available" },
  { user_id: "anna", state: "available" },
  { user_id: "ola", state: "available" },
  { user_id: "piotr", state: "meeting", until: "2026-12-17T15:00:00Z", text: null },
  { user_id: "zofia", state: "focus", until: "2026-12-17T15:00:00Z", text: null },
];

function renderWidget({
  members = MEMBERS,
  membersLoading = false,
  membersError = null as Error | null,
  read = {} as Partial<PeoplePresenceRead>,
} = {}) {
  const refetch = vi.fn();
  useMembersMock.mockReturnValue({
    members,
    total: members.length,
    isLoading: membersLoading,
    error: membersError,
    refetch,
  });
  const retry = vi.fn();
  presenceRead.mockReturnValue({
    presence: new Map(PRESENCE.map((presence) => [presence.user_id, presence])),
    pending: false,
    failed: false,
    retry,
    ...read,
  });
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <ReachableWidget
          title="Who can be reached"
          options={{}}
          period={{ preset: "30d", from: "2026-11-17", to: "2026-12-17" }}
        />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  return { refetch, retry };
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ user: { id: "me" } as never });
});

describe("ReachableWidget", () => {
  it("counts who is available, leaving the reader out, and lists them first", () => {
    renderWidget();

    expect(presenceRead).toHaveBeenCalledWith(["anna", "ola", "piotr", "zofia", "jan"]);
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("listitem")
        .slice(0, 2)
        .map((item) => item.textContent),
    ).toEqual(["AAnnaAvailable", "OEola@example.testAvailable"]);
  });

  it("says where everybody else is", () => {
    renderWidget();

    for (const label of ["Available", "In a meeting", "Focus"]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(screen.queryByText("Away")).toBeNull();
  });

  it("calls a person it cannot place offline", () => {
    renderWidget({ members: [member("me", "Kacper"), member("jan", "Jan")] });

    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("has nobody to show in an organization of one", () => {
    renderWidget({ members: [member("me", "Kacper")] });

    expect(screen.getByText("It's just you")).toBeInTheDocument();
  });

  it("waits while the members or their presence are being read", () => {
    renderWidget({ read: { pending: true } });

    expect(screen.queryByText("people available now")).toBeNull();
    expect(screen.queryByText("It's just you")).toBeNull();
  });

  it("offers a retry when the members cannot be read", async () => {
    const { refetch } = renderWidget({ membersError: new Error("502") });

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(refetch).toHaveBeenCalled();
  });

  it("asks for nobody's members and links to no members page before an organization is chosen", () => {
    useOrgStore.setState({ activeOrgId: null });
    useAuthStore.setState({ user: null });
    renderWidget({ members: [] });

    expect(useMembersMock).toHaveBeenCalledWith("");
    expect(screen.queryByRole("link", { name: "See all" })).toBeNull();
  });

  it("asks again for presence it could not read", async () => {
    const { retry } = renderWidget({ read: { failed: true } });

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(retry).toHaveBeenCalled();
  });
});
