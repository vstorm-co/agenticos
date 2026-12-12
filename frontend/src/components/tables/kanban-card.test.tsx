import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { cardHeading, KanbanCard, KanbanFields, LaneCount, LaneSum, sumOf } from "./kanban-card";
import { TableDisplayContext } from "./table-display-context";
import { DEFAULT_TABLE_DISPLAY } from "@/lib/table-display";
import type { AgentPresence } from "@/lib/agent-presence-api";
import type { ColumnDef, RecordRead } from "@/types/tables";

function column(id: string, label: string, type: ColumnDef["type"]): ColumnDef {
  return { id, label, type, nullable: true, default: null, options: [], archived: false };
}

function record(values: RecordRead["values"]): RecordRead {
  return {
    id: "r1",
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values,
    revision: 1,
    created_at: "2026-12-01T00:00:00Z",
  };
}

const KEY = column("key", "Key", "autonumber");
const SUMMARY = column("summary", "Summary", "text");
const POINTS = column("points", "Points", "number");
const boolLabel = (value: boolean) => (value ? "Yes" : "No");

describe("cardHeading", () => {
  it("leads with the key when no text column holds anything", () => {
    const heading = cardHeading(record({ key: 5, summary: [] }), KEY, [SUMMARY]);
    expect(heading).toEqual({ keyColumn: null, headline: KEY, rest: [SUMMARY] });
  });
});

describe("sumOf", () => {
  it("counts only the numbers a column holds", () => {
    const records = [record({ points: 3 }), record({ points: "4" }), record({})];
    expect(sumOf(records, POINTS)).toBe(3);
  });
});

describe("KanbanFields", () => {
  it("shows a date behind its calendar, a link as text, and wraps prose when the view does", () => {
    render(
      <TableDisplayContext.Provider value={{ ...DEFAULT_TABLE_DISPLAY, wrap_text: true }}>
        <KanbanFields
          record={record({ due: "2026-12-24", site: "https://example.com", summary: "Long" })}
          properties={[column("due", "Due", "date"), column("site", "Site", "url"), SUMMARY]}
          boolLabel={boolLabel}
        />
      </TableDisplayContext.Provider>,
    );

    expect(screen.getByTitle("Due").querySelector("svg")).not.toBeNull();
    expect(screen.getByTitle("Site")).toHaveTextContent("https://example.com");
    expect(screen.getByTitle("Summary")).toHaveClass("whitespace-pre-wrap");
  });
});

describe("KanbanCard", () => {
  it("names an agent at work by name when it has no run to describe", () => {
    const helper = column("helpers", "Helpers", "agent");
    const agent: AgentPresence = {
      agent_id: "a1",
      name: "Scout",
      slug: "scout",
      has_avatar: false,
      avatar_color: null,
      pinned: false,
      draft: false,
      last_conversation_id: null,
      state: "working",
      runs: [],
    };
    render(
      <KanbanCard
        record={record({ summary: "Launch", helpers: ["a1"] })}
        titleColumn={SUMMARY}
        properties={[]}
        boolLabel={boolLabel}
        dragProps={{}}
        onOpen={vi.fn()}
        conflict={false}
        onReload={vi.fn()}
        onDiscard={vi.fn()}
        moveTargets={[]}
        onMoveTo={vi.fn()}
        canEdit={false}
        agentColumns={[helper]}
        presence={new Map([["a1", agent]])}
      />,
    );

    const line = document.querySelector("[data-kanban-agents] li")!;
    expect(line).toHaveTextContent("Scout");
    expect(line).not.toHaveTextContent("·");
  });
});

describe("LaneCount", () => {
  it("calls a lane with more cards than loaded over a limit it already reaches", () => {
    // Codex on #3959: 25 loaded of 30 read "25/25" as within the limit.
    render(<LaneCount count={25} limit={25} more />);
    const badge = screen.getByText("25+/25");
    expect(badge).toHaveAttribute("data-over-limit", "true");
    expect(badge).toHaveAttribute("title", "25+ cards, over the limit of 25");
  });

  it("does not call a lane within its limit while more of it is to load", () => {
    render(<LaneCount count={25} limit={30} more />);
    const badge = screen.getByText("25+/30");
    expect(badge).not.toHaveAttribute("data-over-limit");
    expect(badge).toHaveAttribute("title", "At least 25 cards, against a limit of 30");
  });

  it("counts a lane loaded whole as it is", () => {
    render(<LaneCount count={3} limit={5} />);
    expect(screen.getByText("3/5")).toHaveAttribute("title", "3 cards of a limit of 5");
  });

  it("does not call a lane over its limit because other lanes have unloaded cards", () => {
    // #3959 review: a board with 499 cards in B left to load flagged A's 2 of 2.
    render(<LaneCount count={2} limit={2} partial />);
    const badge = screen.getByText("2+/2");
    expect(badge).not.toHaveAttribute("data-over-limit");
    expect(badge).toHaveAttribute("title", "At least 2 cards, against a limit of 2");
  });
});

describe("LaneSum", () => {
  const points = {
    id: "p",
    label: "Points",
    type: "number",
    nullable: true,
    default: null,
    options: [],
    archived: false,
  } as const;
  const records = [1, -4].map((value, index) => ({
    id: `r${index}`,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values: { p: value },
    revision: 1,
    created_at: "2026-12-01T00:00:00Z",
  }));

  it("says a total covers only the loaded cards while more are to load", () => {
    // #3959 review: the header read as the whole lane's total.
    const { rerender } = render(<LaneSum records={records} column={points} />);
    expect(screen.getByText("-3 Points")).toBeInTheDocument();
    rerender(<LaneSum records={records} column={points} partial />);
    expect(screen.getByText("-3 Points across the 2 loaded cards")).toBeInTheDocument();
  });
});
