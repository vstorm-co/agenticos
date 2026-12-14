import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type {
  EstateItem,
  HousekeepingFinding,
  MemberEstate,
  WindDownItem,
} from "@/lib/housekeeping-api";
import { MemberReviewBadge } from "../member-review-badge";
import { DetailEstate } from "./detail-estate";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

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

function estate(items: EstateItem[], personal = 0): MemberEstate {
  return {
    membership_id: MEMBER,
    user_id: "u1",
    name: "Ada Lovelace",
    since: "2026-11-01T00:00:00Z",
    items,
    personal,
  };
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const get = vi.mocked(apiClient.get);
const post = vi.mocked(apiClient.post);

beforeEach(() => {
  get.mockReset();
  post.mockReset();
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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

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
    const [message, options] = vi.mocked(toast.success).mock.lastCall as [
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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 201 items" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const sent = () => post.mock.calls.map(([, body]) => (body as { items: WindDownItem[] }).items);
    expect(sent()[0]!.some((item) => item.resource_type === "agent")).toBe(false);
    expect(sent()[1]).toEqual([{ resource_type: "agent", resource_id: "a1", action: "archive" }]);

    const [, options] = vi.mocked(toast.success).mock.lastCall as [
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
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 201 items" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    const [message, options] = vi.mocked(toast.success).mock.lastCall as [
      string,
      { action: { label: string; onClick: () => void } },
    ];
    expect(message).toBe("200 items wound down");
    expect(options.action.label).toBe("Undo");
  });

  it("shows a refused wind-down as an error", async () => {
    get.mockResolvedValue(estate([AGENT]));
    post.mockRejectedValue(new Error("boom"));
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Wind down 1 item" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("says so when the member owns nothing to wind down, and links to removing them", async () => {
    get.mockResolvedValue(estate([]));
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

    expect(
      await screen.findByText("They own nothing here that housekeeping can wind down."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Remove the member on the Members tab" }),
    ).toHaveAttribute("href", "/orgs/org-1/members");
  });

  it("offers a retry when the estate cannot be read", async () => {
    get.mockRejectedValueOnce(new Error("down")).mockResolvedValue(estate([AGENT]));
    render(<DetailEstate membershipId={MEMBER} />, { wrapper });

    expect(await screen.findByText("What this member owns could not be loaded.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("checkbox", { name: "Choose Support" })).toBeChecked();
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
