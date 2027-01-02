import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pencil, Trash2, Users } from "lucide-react";
import { describe, expect, it, vi } from "vitest";

import { AccessLabel } from "@/components/sharing/access-label";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { CountPill } from "@/components/ui/count-pill";
import { EmptyNote } from "@/components/ui/empty-note";
import { FilterChip } from "@/components/ui/filter-chip";
import { Meter } from "@/components/ui/meter";
import { PhoneSectionList } from "@/components/ui/phone-section-list";
import { RowActions } from "@/components/ui/row-actions";
import { StepBars } from "@/components/ui/step-bars";
import { openRowActions } from "@/test-utils/row-actions";

describe("RowActions", () => {
  it("draws no control when nothing may be done", () => {
    render(<RowActions name="Refunds" actions={[false, null, undefined]} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("puts what takes something away last, after a rule", async () => {
    const remove = vi.fn();
    render(
      <RowActions
        name="Refunds"
        actions={[
          { key: "x", label: "Delete", icon: Trash2, destructive: true, onSelect: remove },
          { key: "e", label: "Edit", icon: Pencil, href: "/refunds" },
        ]}
      />,
    );
    const menu = await openRowActions("Refunds");
    expect(menu.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Edit",
      "Delete",
    ]);
    expect(menu.getByRole("separator")).toBeInTheDocument();
    expect(menu.getByRole("menuitem", { name: "Edit" })).toHaveAttribute("href", "/refunds");
    await userEvent.click(menu.getByRole("menuitem", { name: "Delete" }));
    expect(remove).toHaveBeenCalledOnce();
  });

  it("shows a disabled action with its reason, and does not run it", async () => {
    const onSelect = vi.fn();
    render(
      <RowActions
        name="Refunds"
        actions={[
          { key: "e", label: "Edit", icon: Pencil, disabled: true, hint: "Read only", onSelect },
        ]}
      />,
    );
    const item = (await openRowActions("Refunds")).getByRole("menuitem", { name: "Edit" });
    expect(item).toHaveAttribute("aria-disabled", "true");
    expect(item).toHaveAttribute("title", "Read only");
    expect(onSelect).not.toHaveBeenCalled();
  });
});

describe("FilterChip", () => {
  it("says it is pressed, or selected when it is a tab", () => {
    render(
      <>
        <FilterChip active>Newest</FilterChip>
        <div role="tablist">
          <FilterChip role="tab" active={false}>
            Largest
          </FilterChip>
        </div>
      </>,
    );
    expect(screen.getByRole("button", { name: "Newest", pressed: true })).toBeInTheDocument();
    const tab = screen.getByRole("tab", { name: "Largest", selected: false });
    expect(tab).not.toHaveAttribute("aria-pressed");
  });
});

describe("Meter", () => {
  it("is decoration without a label", () => {
    render(<Meter share={0.5} />);
    expect(screen.queryByRole("meter")).toBeNull();
  });

  it.each([
    [0.42, "42"],
    [3, "100"],
    [-1, "0"],
    [Number.NaN, "0"],
  ])("draws a share of %s as %s percent", (share, percent) => {
    render(<Meter share={share} label="Budget used" />);
    const meter = screen.getByRole("meter", { name: "Budget used" });
    expect(meter).toHaveAttribute("aria-valuenow", percent);
    expect(meter.firstElementChild).toHaveStyle({ width: `${percent}%` });
  });
});

describe("StepBars", () => {
  it("says every bar in words and scales to the tallest", () => {
    render(
      <StepBars
        label="Runs by day"
        bars={[
          { key: "mon", value: 2, said: "Monday: 2" },
          { key: "tue", value: 4, said: "Tuesday: 4" },
        ]}
      />,
    );
    const bars = screen.getAllByRole("listitem");
    expect(bars.map((bar) => bar.textContent)).toEqual(["Monday: 2", "Tuesday: 4"]);
    expect(bars[0]!.lastElementChild).toHaveStyle({ height: "50%" });
  });

  it("draws nothing for a period with nothing in it", () => {
    const { container } = render(
      <StepBars label="Runs by day" bars={[{ key: "mon", value: 0, said: "Monday: 0" }]} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("EmptyNote", () => {
  it("offers its one way out, and stands in for rows as a list item", () => {
    render(
      <ul>
        <EmptyNote as="li" icon={Users} title="Nobody here" action={<button>Invite</button>}>
          Invite someone to start.
        </EmptyNote>
      </ul>,
    );
    expect(screen.getByRole("listitem")).toHaveTextContent("Nobody hereInvite someone to start.");
    expect(screen.getByRole("button", { name: "Invite" })).toBeInTheDocument();
  });
});

describe("ConfirmDialog with its own trigger", () => {
  it("asks first, and closes once confirmed", async () => {
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog trigger={<button>Remove</button>} title="Remove it?" onConfirm={onConfirm} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onConfirm).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

it("writes who has access out in full on hover, and a count as it is", () => {
  render(
    <>
      <AccessLabel icon={Users} label="Everyone in Support" />
      <CountPill>12</CountPill>
    </>,
  );
  expect(screen.getByTitle("Everyone in Support")).toHaveTextContent("Everyone in Support");
  expect(screen.getByText("12")).toBeInTheDocument();
});

it("lists a page's sections on a phone with what each is set to", async () => {
  const onOpen = vi.fn();
  render(
    <PhoneSectionList
      label="Sections"
      sections={[{ id: "limits", label: "Limits", said: "$20 a month", icon: Users }]}
      onOpen={onOpen}
    />,
  );
  expect(screen.getByRole("list", { name: "Sections" })).toHaveTextContent("$20 a month");
  await userEvent.click(screen.getByRole("button", { name: /Limits/ }));
  expect(onOpen).toHaveBeenCalledWith("limits");
});
