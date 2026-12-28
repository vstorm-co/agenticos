import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BookOpen } from "lucide-react";
import { describe, expect, it, vi } from "vitest";

import { ListCard, ListCardEmpty, ListCardFootRow } from "./list-card";

describe("ListCard", () => {
  it("omits a redundant count-only header but retains actual controls", () => {
    const { rerender } = render(
      <ListCard namedByPage title="Channels">
        <p>rows</p>
      </ListCard>,
    );
    expect(screen.getByText("Channels").parentElement).toHaveAttribute("hidden");
    expect(screen.getByText("rows")).toBeVisible();
    rerender(
      <ListCard namedByPage title="Channels" controls={<input aria-label="Find channel" />}>
        <p>rows</p>
      </ListCard>,
    );
    expect(screen.getByRole("textbox", { name: "Find channel" })).toBeVisible();
    expect(screen.getByText("Channels").parentElement).not.toHaveAttribute("hidden");
  });

  it("keeps the toolbar inside the frame of a framed page list", () => {
    const { container } = render(
      <ListCard namedByPage framed title="Approvals" action={<button>Export</button>}>
        <p>rows</p>
      </ListCard>,
    );
    const frame = container.querySelector('[data-list-frame="card"]');
    expect(frame).toHaveClass("border");
    expect(frame).toContainElement(screen.getByRole("button", { name: "Export" }));
    expect(frame).toContainElement(screen.getByText("rows"));
  });

  it("keeps a flat gallery and toolbar through loading and results", () => {
    const { container, rerender } = render(
      <ListCard
        layout="grid"
        namedByPage
        title="Skills"
        counted={null}
        controls={<button>search</button>}
      >
        <p>cards</p>
      </ListCard>,
    );
    expect(container.firstElementChild).not.toHaveClass("bg-card", "border");
    expect(container.querySelector(".animate-pulse")).not.toBeNull();
    expect(screen.getByRole("button", { name: "search" })).toBeVisible();
    rerender(
      <ListCard layout="grid" namedByPage title="Skills" counted="2 skills">
        <p>cards</p>
      </ListCard>,
    );
    expect(screen.getByText("2 skills")).toBeVisible();
    expect(container.firstElementChild).not.toHaveClass("bg-card", "border");
  });

  it("keeps the frame and title in every state, counting once the server answered", () => {
    render(
      <ListCard title="Skills" counted="40 skills">
        <p>rows</p>
      </ListCard>,
    );

    expect(screen.getByText("Skills")).toBeInTheDocument();
    expect(screen.getByText("40 skills")).toBeInTheDocument();
    expect(screen.getByText("rows")).toBeInTheDocument();
  });

  it("draws a skeleton rather than claiming a count nothing has said yet", () => {
    const { container } = render(
      <ListCard title="Keys" counted={null}>
        <p>rows</p>
      </ListCard>,
    );

    expect(screen.queryByText("0")).not.toBeInTheDocument();
    expect(container.querySelector(".animate-pulse")).not.toBeNull();
  });

  it("renders the caller's controls in the header", () => {
    render(
      <ListCard title="Skills" counted="1 skill" controls={<button>search</button>}>
        <p>rows</p>
      </ListCard>,
    );

    expect(screen.getByRole("button", { name: "search" })).toBeInTheDocument();
  });

  it("leads with the count under a page that names it, keeping the title for a screen reader", () => {
    const { container, rerender } = render(
      <ListCard title="Skills" counted="40 skills" namedByPage controls={<button>search</button>}>
        <p>rows</p>
      </ListCard>,
    );

    expect(screen.getByText("Skills")).toHaveClass("sr-only");
    expect(screen.getByText("40 skills")).toBeVisible();
    expect(screen.getByRole("button", { name: "search" })).toBeInTheDocument();

    rerender(
      <ListCard title="Skills" counted={null} namedByPage>
        <p>rows</p>
      </ListCard>,
    );
    expect(container.querySelector(".animate-pulse")).not.toBeNull();
  });

  it("removes an empty toolbar from keyboard navigation and restores it with results", async () => {
    const user = userEvent.setup();
    const view = (empty: boolean) => (
      <ListCard
        title="Skills"
        counted={empty ? "0 skills" : "1 skill"}
        namedByPage
        empty={empty}
        controls={<input aria-label="Search skills" />}
      >
        <button>Create skill</button>
      </ListCard>
    );
    const { rerender } = render(view(true));
    expect(screen.queryByRole("textbox", { name: "Search skills" })).toBeNull();
    await user.tab();
    expect(screen.getByRole("button", { name: "Create skill" })).toHaveFocus();
    rerender(view(false));
    expect(screen.getByRole("textbox", { name: "Search skills" })).toBeVisible();
  });

  it("drops the toolbar over an empty list, leaving the empty state to say so", () => {
    render(
      <ListCard title="Skills" counted="0 skills" namedByPage empty>
        <p>No skills yet</p>
      </ListCard>,
    );

    expect(screen.getByText("0 skills").parentElement).toHaveAttribute("hidden");
    expect(screen.getByText("No skills yet")).toBeVisible();
  });
});

describe("ListCard's content padding", () => {
  it("is tighter on a phone by default, and keeps the caller's other classes", () => {
    render(
      <ListCard title="Skills" counted="2" contentClassName="space-y-4">
        <p>body</p>
      </ListCard>,
    );

    expect(screen.getByText("body").parentElement).toHaveClass("p-3", "sm:p-6", "space-y-4");
  });

  it("stays flush when the caller asks for no padding, on every screen", () => {
    // Merged, `p-0` dropped `p-3` but kept `sm:p-6`: a flush table regained an
    // inset from the small breakpoint up.
    render(
      <ListCard title="Runs" counted="2" contentClassName="p-0">
        <p>table</p>
      </ListCard>,
    );

    const content = screen.getByText("table").parentElement;
    expect(content).toHaveClass("p-0");
    expect(content).not.toHaveClass("sm:p-6");
  });

  it("keeps the default on the sides a caller's own padding does not set", () => {
    render(
      <ListCard title="Workspaces" counted="4" contentClassName="pb-6">
        <p>grid</p>
      </ListCard>,
    );

    const content = screen.getByText("grid").parentElement;
    expect(content).toHaveClass("p-6", "pb-6");
    expect(content).not.toHaveClass("sm:p-6");
  });
});

describe("ListCardEmpty", () => {
  it("keeps the fading icon row around the section icon at all widths", () => {
    const { container } = render(<ListCardEmpty icon={BookOpen} title="Nothing here" />);
    const icons = Array.from(container.querySelectorAll("svg"));
    expect(icons).toHaveLength(5);
    expect(icons[2]).toHaveClass("lucide-book-open");
    for (const [index, icon] of icons.entries()) {
      expect(icon.parentElement).not.toHaveClass("md:hidden");
      if (index !== 2)
        expect(icon.parentElement).toHaveClass(index % 2 === 0 ? "opacity-15" : "opacity-40");
    }
  });

  it("only replaces the phone create action while the matching button is visible", () => {
    const create = { label: "New skill", onClick: vi.fn(), repeatsPageCreate: true };
    const { container, rerender } = render(
      <ListCardEmpty icon={BookOpen} title="No skills yet" cta={create} />,
    );
    expect(container.firstElementChild).toHaveAttribute("data-empty-create", "true");
    rerender(
      <ListCardEmpty icon={BookOpen} title="No matches" cta={create} onClearFilters={vi.fn()} />,
    );
    expect(container.firstElementChild).not.toHaveAttribute("data-empty-create");
    rerender(<ListCardEmpty error={new Error("Offline")} onRetry={vi.fn()} />);
    expect(container.firstElementChild).not.toHaveAttribute("data-empty-create");
  });

  it("says what is missing and offers the way out", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <ListCardEmpty
        icon={BookOpen}
        title="No skills yet"
        description="Write one down."
        cta={{ label: "New skill", onClick }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "New skill" }));

    expect(screen.getByText("No skills yet")).toBeInTheDocument();
    expect(screen.getByText("Write one down.")).toBeInTheDocument();
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("keeps filtered results near the toolbar with a shared clear action", async () => {
    const clear = vi.fn();
    const { container } = render(
      <ListCardEmpty icon={BookOpen} title="No matches" onClearFilters={clear} />,
    );
    expect(container.firstElementChild).not.toHaveClass("flex-1");
    expect(container.querySelector(".lucide-search")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(clear).toHaveBeenCalledOnce();
  });

  it("offers no button when there is nothing the reader may do", () => {
    render(<ListCardEmpty icon={BookOpen} title="Nothing here" />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers Clear filters instead of the create action while filters hide every row", () => {
    render(
      <ListCardEmpty
        icon={BookOpen}
        title="No matches"
        cta={{ label: "New skill", onClick: vi.fn() }}
        onClearFilters={vi.fn()}
      />,
    );

    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeVisible();
  });

  it("says a failed request failed, with its error and a retry, never 'nothing yet'", async () => {
    const onRetry = vi.fn();
    render(<ListCardEmpty error={new Error("Gateway timeout")} onRetry={onRetry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load this list");
    expect(screen.getByText("Gateway timeout")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("fills a full-height card and centres in it, unless it is a filtered result", () => {
    const { container, rerender } = render(
      <ListCard fill namedByPage empty title="Skills">
        <ListCardEmpty icon={BookOpen} title="No skills yet" />
      </ListCard>,
    );

    const empty = screen.getByText("No skills yet").parentElement;
    expect(empty).toHaveAttribute("data-slot", "list-empty");
    expect(empty).toHaveClass("flex-1", "justify-center");
    expect(container.firstElementChild).toHaveClass("md:flex-1");
    rerender(<ListCardEmpty error={new Error("down")} onRetry={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveClass("flex-1");
  });
});

it("keeps pagination outside the table scrollport at the panel bottom", () => {
  const { container } = render(
    <ListCard fill namedByPage title="Users" counted="9 users" contentClassName="p-0">
      <div role="table">rows</div>
      <ListCardFootRow>
        <button>Next page</button>
      </ListCardFootRow>
    </ListCard>,
  );
  const footer = screen.getByRole("button", { name: "Next page" }).parentElement;
  expect(footer).toHaveClass("sticky", "bottom-0", "mt-auto", "shrink-0", "bg-card");
  expect(footer?.parentElement).toHaveClass("flex", "flex-col", "md:min-h-0", "md:flex-1");
  expect(screen.getByRole("table").contains(footer)).toBe(false);
  expect(container.firstElementChild).toHaveClass("md:flex-1");
  // A phone's list takes its rows' height, so the page is the one scroll.
  expect(container.firstElementChild).not.toHaveClass("flex-1");
});

it("keeps a list's primary action at the header's end, and drops it for an empty list", () => {
  const view = render(
    <ListCard
      title="Members"
      namedByPage
      counted="2 members"
      controls={<input aria-label="Search members" />}
      action={<button>Invite member</button>}
    >
      <p>rows</p>
    </ListCard>,
  );
  const action = screen.getByRole("button", { name: "Invite member" });
  expect(action.closest('[data-slot="list-action"]')).not.toBeNull();
  expect(action.compareDocumentPosition(screen.getByText("2 members"))).toBe(
    Node.DOCUMENT_POSITION_PRECEDING,
  );
  view.rerender(
    <ListCard title="Members" namedByPage empty action={<button>Invite member</button>}>
      <p>No members yet</p>
    </ListCard>,
  );
  expect(screen.queryByRole("button", { name: "Invite member" })).not.toBeInTheDocument();
});
