import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type {
  EstateItem,
  HousekeepingFinding,
  MemberEstate,
  MemberRemoval,
  WindDownItem,
} from "@/lib/housekeeping-api";
import type { OrganizationMember } from "@/types";
import type { PermissionScope } from "@/types/permissions";
import { MemberReviewBadge } from "../member-review-badge";
import { DetailEstate, inStepOrder } from "./detail-estate";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() } };
});
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const people = vi.hoisted(() => ({ members: [] as OrganizationMember[] }));
vi.mock("@/hooks", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks")>()),
  useMembers: () => ({ members: people.members }),
}));
const permissions = vi.hoisted(() => ({ scope: "all" as PermissionScope }));
vi.mock("@/hooks/use-permissions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ scopeOf: () => permissions.scope }),
}));

const MEMBER = "m1";

function entry(overrides: Partial<EstateItem>): EstateItem {
  return {
    resource_type: "agent",
    resource_id: "a1",
    name: "Support",
    others_use: false,
    actions: ["archive"],
    ...overrides,
  };
}

const AGENT = entry({});
const ROUTINE = entry({
  resource_type: "routine",
  resource_id: "r1",
  name: "Digest",
  actions: ["pause", "archive"],
});
const KEY = entry({ resource_type: "api_key", resource_id: "k1", name: "CI", actions: ["revoke"] });
const SHARED = entry({
  resource_type: "knowledge_base",
  resource_id: "b1",
  name: "Handbook",
  others_use: true,
});

function estate(
  items: EstateItem[],
  personal = 0,
  removal: MemberRemoval | null = null,
): MemberEstate {
  return {
    membership_id: MEMBER,
    user_id: "u1",
    name: "Ada Lovelace",
    since: "2026-11-01T00:00:00Z",
    inactive_user_ids: ["u1", "u-quiet"],
    items,
    personal,
    removal,
  };
}

const REMOVAL: MemberRemoval = {
  days_inactive: 120,
  threshold_days: 90,
  revokes: [
    { what: "groups", count: 0 },
    { what: "connected_apps", count: 1 },
    { what: "api_keys", count: 2 },
    { what: "routines", count: 1 },
    { what: "subscription_sign_ins", count: null },
  ],
  owned: 3,
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const get = vi.mocked(apiClient.get);
const post = vi.mocked(apiClient.post);
const put = vi.mocked(apiClient.put);

function person(userId: string, email: string): OrganizationMember {
  return { user_id: userId, email, full_name: null, role: "member" } as OrganizationMember;
}

async function pickOwner(email: string) {
  await userEvent.click(screen.getByRole("button", { name: "Transfer to…" }));
  await userEvent.click(screen.getByRole("combobox"));
  await userEvent.click(await screen.findByRole("option", { name: email }));
}

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.setPointerCapture = () => {};
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  put.mockReset();
  people.members = [
    person("u1", "ada@example.com"),
    person("u-quiet", "quiet@example.com"),
    person("u-grace", "grace@example.com"),
  ];
  permissions.scope = "all";
  vi.mocked(toast.success).mockReset();
  vi.mocked(toast.error).mockReset();
});
afterEach(cleanup);

describe("an inactive member's review", () => {
  it("leaves what others use unchosen and winds the rest down with each item's own step", async () => {
    get.mockResolvedValue(estate([AGENT, ROUTINE, KEY, SHARED], 2));
    post.mockImplementationOnce(async () => {
      get.mockResolvedValue(estate([SHARED], 2));
      return {
        outcomes: [
          {
            resource_type: "agent",
            resource_id: "a1",
            action: "archive",
            done: true,
            message: null,
          },
          {
            resource_type: "routine",
            resource_id: "r1",
            action: "pause",
            done: true,
            message: null,
          },
          {
            resource_type: "api_key",
            resource_id: "k1",
            action: "revoke",
            done: true,
            message: null,
          },
        ],
      };
    });
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    expect(await screen.findByRole("checkbox", { name: "Choose Handbook" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Choose Digest" })).toBeChecked();
    expect(screen.getByText(/Others still use this/)).toBeInTheDocument();
    expect(
      screen.getByText(/2 watches or personal knowledge bases are theirs alone/),
    ).toBeVisible();
    expect(screen.getByText(/A revoked API key cannot be restored/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Wind down 3 items" }));

    expect(post).toHaveBeenCalledWith(`/housekeeping/members/${MEMBER}/wind-down`, {
      items: [
        { resource_type: "routine", resource_id: "r1", action: "pause" },
        { resource_type: "api_key", resource_id: "k1", action: "revoke" },
        { resource_type: "agent", resource_id: "a1", action: "archive" },
      ],
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [message, options] = vi.mocked(toast.success).mock.lastCall as unknown as [
      string,
      { action: { label: string; onClick: () => void } },
    ];
    expect(message).toBe("3 items wound down");
    expect(options.action.label).toBe("Undo");

    post.mockResolvedValue({
      outcomes: [
        {
          resource_type: "agent",
          resource_id: "a1",
          action: "unarchive",
          done: true,
          message: null,
        },
        {
          resource_type: "routine",
          resource_id: "r1",
          action: "resume",
          done: false,
          message: "Review this routine's sources before running it again",
        },
      ],
    });
    await waitFor(() =>
      expect(screen.queryByRole("checkbox", { name: "Choose Support" })).toBeNull(),
    );
    options.action.onClick();

    await waitFor(() =>
      expect(post).toHaveBeenLastCalledWith(`/housekeeping/members/${MEMBER}/wind-down`, {
        items: [
          { resource_type: "agent", resource_id: "a1", action: "unarchive" },
          { resource_type: "routine", resource_id: "r1", action: "resume" },
        ],
      }),
    );
    await waitFor(() => expect(toast.success).toHaveBeenLastCalledWith("1 item brought back", {}));
    expect(
      await screen.findByText(
        "Digest was not changed: Review this routine's sources before running it again",
      ),
    ).toBeInTheDocument();
  });

  it("says which items were refused, and why, beside the ones that were done", async () => {
    get.mockResolvedValue(estate([AGENT, ROUTINE]));
    post.mockImplementation(async () => {
      get.mockResolvedValue(estate([ROUTINE]));
      return {
        outcomes: [
          {
            resource_type: "agent",
            resource_id: "a1",
            action: "archive",
            done: true,
            message: null,
          },
          {
            resource_type: "routine",
            resource_id: "r1",
            action: "pause",
            done: false,
            message: "This routine is already paused",
          },
        ],
      };
    });
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 2 items" }));

    await waitFor(() =>
      expect(screen.queryByRole("checkbox", { name: "Choose Support" })).toBeNull(),
    );
    expect(
      screen.getByText("Digest was not changed: This routine is already paused"),
    ).toBeInTheDocument();
    expect(toast.success).toHaveBeenCalledWith("1 item wound down", expect.anything());
  });

  it("chooses items by hand, names an unnamed one by its kind, and refuses to wind down nothing", async () => {
    const unnamed = entry({ resource_type: "skill", resource_id: "s1", name: "" });
    get.mockResolvedValue(estate([SHARED, unnamed]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("checkbox", { name: "Choose Skill" }));
    expect(screen.getByRole("button", { name: "Wind down" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Choose Handbook" }));
    expect(screen.getByRole("button", { name: "Wind down 1 item" })).toBeEnabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Choose Handbook" }));
    expect(screen.getByRole("button", { name: "Wind down" })).toBeDisabled();
  });

  it("sends more items than one request takes in batches the server accepts", async () => {
    const many = Array.from({ length: 201 }, (_, index) =>
      entry({ resource_id: `a${index}`, name: `Agent ${index}` }),
    );
    get.mockResolvedValue(estate(many));
    post.mockImplementation(async (_path, body) => ({
      outcomes: (body as { items: { resource_id: string }[] }).items.map((item) => ({
        ...item,
        done: true,
        message: null,
      })),
    }));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 201 items" }));

    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(post.mock.calls.map(([, body]) => (body as { items: unknown[] }).items.length)).toEqual([
      200, 1,
    ]);
    expect(vi.mocked(toast.success).mock.lastCall?.[0]).toBe("201 items wound down");
  });

  it("puts agents last across every batch on the way down and first on the way back", async () => {
    const routines = Array.from({ length: 200 }, (_, index) =>
      entry({
        resource_type: "routine",
        resource_id: `r${index}`,
        name: `Routine ${index}`,
        actions: ["pause"],
      }),
    );
    get.mockResolvedValue(estate([AGENT, ...routines]));
    post.mockImplementation(async (_path, body) => ({
      outcomes: (body as { items: WindDownItem[] }).items.map((item) => ({
        ...item,
        done: true,
        message: null,
      })),
    }));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 201 items" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const sent = () => post.mock.calls.map(([, body]) => (body as { items: WindDownItem[] }).items);
    expect(sent()[0]!.some((item) => item.resource_type === "agent")).toBe(false);
    expect(sent()[1]).toEqual([{ resource_type: "agent", resource_id: "a1", action: "archive" }]);

    const [, options] = vi.mocked(toast.success).mock.lastCall as unknown as [
      string,
      { action: { label: string; onClick: () => void } },
    ];
    options.action.onClick();
    await waitFor(() => expect(post).toHaveBeenCalledTimes(4));
    expect(sent()[2]![0]).toEqual({
      resource_type: "agent",
      resource_id: "a1",
      action: "unarchive",
    });
    expect(sent()[3]).toHaveLength(1);
  });

  it("keeps what earlier batches did, and their Undo, when a later batch fails", async () => {
    const many = Array.from({ length: 201 }, (_, index) =>
      entry({ resource_id: `a${index}`, name: `Agent ${index}` }),
    );
    get.mockResolvedValue(estate(many));
    post
      .mockImplementationOnce(async (_path, body) => ({
        outcomes: (body as { items: WindDownItem[] }).items.map((item) => ({
          ...item,
          done: true,
          message: null,
        })),
      }))
      .mockRejectedValueOnce(new Error("boom"));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 201 items" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    const [message, options] = vi.mocked(toast.success).mock.lastCall as unknown as [
      string,
      { action: { label: string; onClick: () => void } },
    ];
    expect(message).toBe("200 items wound down");
    expect(options.action.label).toBe("Undo");
  });

  it("shows a refused wind-down as an error", async () => {
    get.mockResolvedValue(estate([AGENT]));
    post.mockRejectedValue(new Error("boom"));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 1 item" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("says so when the member owns nothing to wind down, and links to removing them", async () => {
    get.mockResolvedValue(estate([]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    expect(
      await screen.findByText("They own nothing here that housekeeping can wind down."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Remove the member on the Members tab" }),
    ).toHaveAttribute("href", "/orgs/org-1/members");
  });

  it("offers a retry when the estate cannot be read", async () => {
    get.mockRejectedValueOnce(new Error("down")).mockResolvedValue(estate([AGENT]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    expect(await screen.findByText("What this member owns could not be loaded.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("checkbox", { name: "Choose Support" })).toBeChecked();
  });
});

describe("handing a member's items to someone else", () => {
  const MOVABLE = entry({ actions: ["archive", "transfer"] });
  const MOVABLE_ROUTINE = entry({
    resource_type: "routine",
    resource_id: "r1",
    name: "Digest",
    actions: ["pause", "archive", "transfer"],
    agent_id: "a1",
  });

  it("offers neither the member nor anyone else who stopped acting, and hands over what can move", async () => {
    get.mockResolvedValue(estate([MOVABLE, MOVABLE_ROUTINE, KEY]));
    post.mockResolvedValue({
      outcomes: [
        {
          resource_type: "agent",
          resource_id: "a1",
          action: "transfer",
          done: true,
          message: null,
        },
        {
          resource_type: "routine",
          resource_id: "r1",
          action: "transfer",
          done: true,
          message: null,
        },
      ],
    });
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    await screen.findByRole("checkbox", { name: "Choose Digest" });

    await userEvent.click(screen.getByRole("button", { name: "Transfer to…" }));
    await userEvent.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("option", { name: "ada@example.com" })).toBeNull();
    expect(screen.queryByRole("option", { name: "quiet@example.com" })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: "grace@example.com" }));
    expect(screen.getByText(/1 item you picked can't change hands/)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Hand 2 items to grace@example.com" }),
    );

    expect(post).toHaveBeenCalledWith(`/housekeeping/members/${MEMBER}/wind-down`, {
      items: [
        { resource_type: "agent", resource_id: "a1", action: "transfer", to_user_id: "u-grace" },
        { resource_type: "routine", resource_id: "r1", action: "transfer", to_user_id: "u-grace" },
      ],
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [message, options] = vi.mocked(toast.success).mock.lastCall as unknown as [
      string,
      { action: { onClick: () => void } },
    ];
    expect(message).toBe("2 items now belong to grace@example.com");

    put.mockResolvedValue({});
    options.action.onClick();
    await waitFor(() =>
      expect(toast.success).toHaveBeenLastCalledWith(
        "2 items handed back. A routine the hand-over paused stays paused until it is reviewed again.",
      ),
    );
    expect(put).toHaveBeenCalledWith("/agents/a1/triggers/r1/owner", { user_id: "u1" });
    expect(put).toHaveBeenCalledWith("/agents/a1/owner", {
      user_id: "u1",
      keep_previous_owner: false,
    });
  });

  it("offers no Undo to a reviewer who may not hand over anybody's, and none for nothing done", async () => {
    permissions.scope = "own";
    get.mockResolvedValue(estate([MOVABLE]));
    post.mockResolvedValue({
      outcomes: [
        {
          resource_type: "agent",
          resource_id: "a1",
          action: "transfer",
          done: false,
          message: "Their role can't manage this kind of thing.",
        },
      ],
    });
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    await screen.findByRole("checkbox", { name: "Choose Support" });
    await pickOwner("grace@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Hand 1 item to grace@example.com" }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Nothing changed hands", { action: undefined }),
    );
    expect(
      screen.getByText("Support was not changed: Their role can't manage this kind of thing."),
    ).toBeInTheDocument();
  });

  it("says when handing back stops part-way, and what it did hand back", async () => {
    get.mockResolvedValue(
      estate([
        MOVABLE,
        entry({
          resource_type: "skill",
          resource_id: "s1",
          name: "Refunds",
          actions: ["archive", "transfer"],
        }),
      ]),
    );
    post.mockResolvedValue({
      outcomes: [
        {
          resource_type: "skill",
          resource_id: "s1",
          action: "transfer",
          done: true,
          message: null,
        },
        {
          resource_type: "agent",
          resource_id: "a1",
          action: "transfer",
          done: true,
          message: null,
        },
      ],
    });
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    await screen.findByRole("checkbox", { name: "Choose Refunds" });
    await pickOwner("grace@example.com");
    await userEvent.click(
      screen.getByRole("button", { name: "Hand 2 items to grace@example.com" }),
    );
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [, options] = vi.mocked(toast.success).mock.lastCall as unknown as [
      string,
      { action: { onClick: () => void } },
    ];

    put.mockResolvedValueOnce({}).mockRejectedValueOnce(new ApiError(403, "Refused"));
    options.action.onClick();
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    await waitFor(() => expect(toast.success).toHaveBeenLastCalledWith("1 item handed back"));
  });

  it("shows a refused hand-over as an error and claims nothing changed hands", async () => {
    get.mockResolvedValue(estate([MOVABLE]));
    post.mockRejectedValue(new ApiError(500, "Server error"));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    await screen.findByRole("checkbox", { name: "Choose Support" });
    await pickOwner("grace@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Hand 1 item to grace@example.com" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("cannot be started without a member, or with nothing that can move", async () => {
    get.mockResolvedValue(estate([KEY]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    expect(await screen.findByRole("button", { name: "Transfer to…" })).toBeDisabled();
    cleanup();

    get.mockResolvedValue(estate([MOVABLE]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Transfer to…" }));
    expect(screen.getByRole("button", { name: "Transfer ownership" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the members page badge", () => {
  const FINDING = {
    id: "f1",
    resource_type: "member",
    resource_id: MEMBER,
    snoozed_until: null,
  } as HousekeepingFinding;

  it("links to the member's review while one is open", async () => {
    get.mockResolvedValue({ items: [FINDING], total: 1 });
    render(<MemberReviewBadge membershipId={MEMBER} />, { wrapper });

    expect(await screen.findByRole("link", { name: /Inactive · review/ })).toHaveAttribute(
      "href",
      `/housekeeping?item=member:${MEMBER}`,
    );
  });

  it("draws nothing for a member with no review open", async () => {
    get.mockResolvedValue({ items: [FINDING], total: 1 });
    render(<MemberReviewBadge membershipId="m2" />, { wrapper });

    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("the order a batch is sent in", () => {
  const item = (
    resource_type: WindDownItem["resource_type"],
    action: WindDownItem["action"],
  ): WindDownItem => ({ resource_type, resource_id: `${resource_type}-${action}`, action });

  it("hands an agent over before the routine that runs it", () => {
    const routine = item("routine", "transfer");
    const agent = item("agent", "transfer");

    expect(inStepOrder([routine, agent])).toEqual([agent, routine]);
  });

  it("archives an agent after its routines and restores it before them", () => {
    expect(inStepOrder([item("agent", "archive"), item("routine", "pause")])).toEqual([
      item("routine", "pause"),
      item("agent", "archive"),
    ]);
    expect(inStepOrder([item("routine", "resume"), item("agent", "unarchive")])).toEqual([
      item("agent", "unarchive"),
      item("routine", "resume"),
    ]);
  });
});

describe("removing an inactive member", () => {
  it("is not offered unless the review says so, and points to the Members tab instead", async () => {
    get.mockResolvedValue(estate([AGENT]));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Remove the member on the Members tab")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove Ada Lovelace/ })).not.toBeInTheDocument();
  });

  it("states what removal ends, what stays theirs and that it cannot be undone", async () => {
    const user = userEvent.setup();
    get.mockResolvedValue(estate([AGENT], 0, REMOVAL));
    render(<DetailEstate membershipId={MEMBER} onRemoved={vi.fn()} />, { wrapper });

    expect(await screen.findByText(/Inactive for 120 days/)).toBeInTheDocument();
    expect(screen.queryByText("Remove the member on the Members tab")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Remove Ada Lovelace/ }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("1 connected app is disconnected")).toBeInTheDocument();
    expect(within(dialog).getByText("2 API keys are revoked")).toBeInTheDocument();
    expect(
      within(dialog).getByText("1 routine they created stops and waits for review"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/subscription sign-ins here are deleted/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/group/)).not.toBeInTheDocument();
    expect(within(dialog).getByText(/3 items they own stay theirs/)).toBeInTheDocument();
    expect(within(dialog).getByText(/This cannot be undone/)).toBeInTheDocument();
  });

  it("removes the member and closes the review when confirmed", async () => {
    const user = userEvent.setup();
    get.mockResolvedValue(estate([AGENT], 0, REMOVAL));
    post.mockResolvedValueOnce(undefined);
    const onRemoved = vi.fn();
    render(<DetailEstate membershipId={MEMBER} onRemoved={onRemoved} />, { wrapper });

    await user.click(await screen.findByRole("button", { name: /Remove Ada Lovelace/ }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove" }),
    );

    await waitFor(() => expect(onRemoved).toHaveBeenCalledOnce());
    expect(post).toHaveBeenCalledWith(`/housekeeping/members/${MEMBER}/remove`);
    expect(toast.success).toHaveBeenCalledWith("Ada Lovelace was removed from the organization");
  });

  it("keeps the review open and says why when the server refuses", async () => {
    const user = userEvent.setup();
    get.mockResolvedValue(estate([AGENT], 0, REMOVAL));
    post.mockRejectedValueOnce(new Error("The member has acted here again"));
    const onRemoved = vi.fn();
    render(<DetailEstate membershipId={MEMBER} onRemoved={onRemoved} />, { wrapper });

    await user.click(await screen.findByRole("button", { name: /Remove Ada Lovelace/ }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove" }),
    );

    await waitFor(() => expect(toast.error).toHaveBeenCalledOnce());
    expect(onRemoved).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
