import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { FindingCard, isUrgent } from "./finding-card";
import type { ResourceRow } from "./sections";

vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
// The Review menu is the dashboard card's, tested there; the card hands it its lead
// suggestion and where the resource lives.
vi.mock("@/components/dashboard/widgets/housekeeping-row-actions", () => ({
  HousekeepingRowActions: ({
    finding,
    open,
  }: {
    finding: HousekeepingFinding;
    open: { href: string };
  }) => <a href={open.href}>{`review ${finding.id}`}</a>,
}));

const HOUR = 60 * 60 * 1000;

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Ticket triage",
    rule: "routine_cadence",
    reason_key: "fires_more_than_read",
    params: { fires: 120, read_every_days: 10 },
    estimated_monthly_usd: "5.79",
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    owner: { user_id: "u1", name: "Olivia Owner" },
    identity: { schedule_kind: "interval", interval_seconds: 21600 },
    ...overrides,
  };
}

function row(overrides: Partial<ResourceRow> = {}): ResourceRow {
  const primary = overrides.primary ?? finding();
  return {
    primary,
    others: [],
    saving: primary.estimated_monthly_usd,
    planned: null,
    ...overrides,
  };
}

function show(of: ResourceRow, { moneyVisible = true, showOwner = true } = {}) {
  return render(
    <TooltipProvider>
      <FindingCard row={of} moneyVisible={moneyVisible} showOwner={showOwner} />
    </TooltipProvider>,
  );
}

describe("a suggestion's card", () => {
  it("names the resource, its type and tag, the saving, the reason and its evidence", () => {
    show(row());
    const card = screen.getByTestId("housekeeping-card");
    expect(within(card).getByRole("link", { name: "Ticket triage" })).toHaveAttribute(
      "href",
      expect.stringContaining("r1"),
    );
    expect(within(card).getByText(/Routine/)).toHaveTextContent("Routine · Every 6 hours");
    expect(within(card).getByText("$5.79")).toBeInTheDocument();
    expect(within(card).getByText("a month")).toBeInTheDocument();
    expect(within(card).getByText("Runs more often than it is read")).toHaveAttribute(
      "title",
      "Runs more often than it is read",
    );
    expect(
      within(card).getByText("Ran 120 times in 30 days; its results are read about every 10 days."),
    ).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "review f1" })).toHaveAttribute(
      "href",
      expect.stringContaining("r1"),
    );
  });

  it("leaves the type out where the list is filtered to it", () => {
    render(
      <TooltipProvider>
        <FindingCard row={row()} moneyVisible showOwner showType={false} />
      </TooltipProvider>,
    );
    expect(screen.getByText("Every 6 hours").parentElement).toHaveTextContent(/^Every 6 hours$/);
  });

  it("says when nothing is saved, and leaves money out for a reader who may not see it", () => {
    const unpriced = show(row({ saving: null }));
    expect(screen.getByText("no saving")).toBeInTheDocument();
    unpriced.unmount();
    show(row(), { moneyVisible: false });
    expect(screen.queryByText("$5.79")).not.toBeInTheDocument();
    expect(screen.queryByText("no saving")).not.toBeInTheDocument();
  });

  it("names a key's prefix in mono and a resource nobody named", () => {
    show(
      row({
        primary: finding({
          resource_type: "api_key",
          resource_name: "",
          identity: { prefix: "aos_39e87ad1" },
        }),
      }),
    );
    expect(screen.getByText("aos_39e87ad1")).toHaveClass("font-mono");
    expect(screen.getByRole("link", { name: "Unnamed resource" })).toBeInTheDocument();
  });

  it("counts the resource's other suggestions and names them on hover", async () => {
    show(
      row({
        others: [
          finding({ id: "f2", rule: "routine_unread", reason_key: "output_unread", params: {} }),
        ],
      }),
    );
    const more = screen.getByText("+1 more");
    fireEvent.pointerMove(more, { pointerType: "mouse" });
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Nobody reads the output");
  });

  it("names the other suggestions to a keyboard and a screen reader", async () => {
    show(
      row({
        others: [
          finding({ id: "f2", rule: "routine_unread", reason_key: "output_unread", params: {} }),
        ],
      }),
    );
    const more = screen.getByRole("button", {
      name: "1 more suggestion: Nobody reads the output",
    });
    act(() => more.focus());
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Nobody reads the output");
  });

  it("leaves the evidence out for a reason this console does not know", () => {
    show(row({ primary: finding({ rule: "new_rule", reason_key: "something_new", params: {} }) }));
    expect(screen.queryByText(/Ran 120 times/)).not.toBeInTheDocument();
  });

  it("names the owner by first name, the organization for what it owns, or nobody", () => {
    const owned = show(row());
    expect(screen.getByText("Olivia")).toBeInTheDocument();
    owned.unmount();
    const unnamed = show(row({ primary: finding({ owner: { user_id: "u2", name: null } }) }));
    expect(screen.getByText("Member")).toBeInTheDocument();
    unnamed.unmount();
    const org = show(row({ primary: finding({ owner: null }) }));
    expect(screen.getByText("The organization")).toBeInTheDocument();
    org.unmount();
    show(row(), { showOwner: false });
    expect(screen.queryByText("Olivia")).not.toBeInTheDocument();
  });

  it("dates a planned action and frames the card in amber within three days", () => {
    const soon = new Date(Date.now() + 24 * HOUR).toISOString();
    const later = new Date(Date.now() + 120 * HOUR).toISOString();
    const urgent = show(row({ planned: { kind: "revoke", warned_at: soon, due_at: soon } }));
    expect(screen.getByTestId("planned-pause")).toHaveTextContent(/Revokes/);
    expect(screen.getByTestId("housekeeping-card")).toHaveClass("border-warning/40");
    urgent.unmount();
    show(row({ planned: { kind: "pause", warned_at: later, due_at: later } }));
    expect(screen.getByTestId("housekeeping-card")).not.toHaveClass("border-warning/40");
  });
});

describe("isUrgent", () => {
  it("is true from three days before the action, and false without one", () => {
    const now = Date.parse("2026-12-11T00:00:00Z");
    const at = (hours: number) => ({
      kind: "pause" as const,
      warned_at: "2026-12-04T00:00:00Z",
      due_at: new Date(now + hours * HOUR).toISOString(),
    });
    expect(isUrgent(at(72), now)).toBe(true);
    expect(isUrgent(at(73), now)).toBe(false);
    expect(isUrgent(null, now)).toBe(false);
  });
});
