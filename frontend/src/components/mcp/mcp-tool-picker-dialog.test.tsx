import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { McpToolPickerDialog } from "./mcp-tool-picker-dialog";
import type { ToolPickerState } from "./mcp-server-list-types";
import type { McpConnectionRecord } from "@/lib/mcp-connections-api";

const CONNECTION = { id: "c1", name: "notion" } as McpConnectionRecord;

const TOOLS = [
  { name: "notion-search", description: "Search the workspace and connected sources." },
  { name: "notion-fetch", description: "Retrieve a page by URL or ID." },
  { name: "notion-create-file-upload", description: "Create a short-lived upload URL." },
];

/**
 * The dialog drives its own state through the caller, so the harness holds it -
 * asserting on a controlled component with a frozen prop would test nothing
 * about what a click does.
 */
function Harness({
  checked,
  submitting = false,
  tools = TOOLS,
  appliesTo = "connection",
  trustReadOnlyHints,
  onSave = vi.fn(),
  onState = () => {},
}: {
  checked?: string[];
  submitting?: boolean;
  tools?: ToolPickerState["tools"];
  appliesTo?: ToolPickerState["appliesTo"];
  trustReadOnlyHints?: boolean;
  onSave?: () => void;
  onState?: (state: ToolPickerState | null) => void;
}) {
  const [state, setState] = useState<ToolPickerState | null>({
    scope: "organization",
    name: CONNECTION.name,
    connection: CONNECTION,
    tools,
    checked: new Set(checked ?? tools.map((tool) => tool.name)),
    appliesTo,
    ...(trustReadOnlyHints === undefined ? {} : { trustReadOnlyHints }),
  });
  onState(state);
  return (
    <McpToolPickerDialog
      toolPicker={state}
      setToolPicker={setState}
      submitting={submitting}
      onSave={onSave}
    />
  );
}

const list = () => within(screen.getByRole("dialog")).queryAllByRole("checkbox");

/**
 * Which of a server's tools it exposes.
 *
 * Notion offers twenty-five and the list was the whole dialog with no way to
 * find one, no count and no way to act on more than one at a time - so the only
 * thing a person is deciding here was the one thing the dialog would not say.
 */
describe("McpToolPickerDialog", () => {
  it("distinguishes declared reads, possible writes and absent annotations", () => {
    render(
      <Harness
        tools={[
          { name: "search", description: "", read_only: true },
          { name: "create", description: "", read_only: false, read_only_hint: false },
          { name: "older", description: "" },
          { name: "legacy-false", description: "", read_only: false },
        ]}
      />,
    );

    expect(screen.getByText("read-only")).toBeInTheDocument();
    expect(screen.getByText("may change data")).toBeInTheDocument();
    expect(screen.getAllByText("not declared")).toHaveLength(2);
  });

  it("says how many of how many are on", () => {
    render(<Harness checked={["notion-search"]} />);

    expect(screen.getByRole("status")).toHaveTextContent("1 of 3 on");
  });

  it("narrows on a description, not only on a name", async () => {
    // Somebody looking for "upload" does not know the tool is called
    // `notion-create-file-upload`.
    render(<Harness />);

    await userEvent.type(screen.getByLabelText("Search tools…"), "short-lived");

    expect(list()).toHaveLength(1);
    expect(screen.getByText("notion-create-file-upload")).toBeVisible();
  });

  it("says so when a search matches nothing", async () => {
    render(<Harness />);

    await userEvent.type(screen.getByLabelText("Search tools…"), "zzz");

    expect(screen.getByText("No tool matches that.")).toBeVisible();
    expect(list()).toHaveLength(0);
  });

  it("turns every tool on at once", async () => {
    render(<Harness checked={[]} />);

    await userEvent.click(screen.getByRole("button", { name: "Select all" }));

    expect(screen.getByRole("status")).toHaveTextContent("3 of 3 on");
  });

  it("turns them all off again", async () => {
    render(<Harness />);

    await userEvent.click(screen.getByRole("button", { name: "Select none" }));

    expect(screen.getByRole("status")).toHaveTextContent("0 of 3 on");
  });

  it("acts on what the search narrowed to, not on the catalogue", async () => {
    // The reason to search first is to act on the result. Selecting none over
    // the whole list would throw away the twenty the reader was not looking at.
    render(<Harness />);
    await userEvent.type(screen.getByLabelText("Search tools…"), "fetch");

    await userEvent.click(screen.getByRole("button", { name: "Select none" }));

    expect(screen.getByRole("status")).toHaveTextContent("2 of 3 on");
  });

  it("toggles one from anywhere on its row", async () => {
    // Twenty-five small targets at the right edge is a lot of travel to switch
    // six things off.
    render(<Harness />);

    await userEvent.click(screen.getByText("Search the workspace and connected sources."));

    expect(screen.getByRole("status")).toHaveTextContent("2 of 3 on");
  });

  it("refuses to save a selection of nothing", async () => {
    render(<Harness checked={[]} />);

    expect(screen.getByRole("button", { name: "Save selection" })).toBeDisabled();
  });

  it("saves what is checked", async () => {
    const onSave = vi.fn();
    render(<Harness onSave={onSave} />);

    await userEvent.click(screen.getByRole("button", { name: "Save selection" }));

    expect(onSave).toHaveBeenCalled();
  });
});

describe("what the dialog says it is deciding", () => {
  /**
   * Both screens draw the same dialog, and it used to carry the servers page's
   * sentence on either - so the Builder said the choice applied to every agent
   * bound to the server and that per-agent selection did not exist, while being
   * the per-agent selection (#1341).
   */
  it("on a connection, says it applies to everything bound to it", () => {
    render(<Harness appliesTo="connection" />);

    expect(screen.getByText(/applies to every agent bound to this server/)).toBeVisible();
  });

  it("on an agent, says it narrows within the connection's own list", () => {
    render(<Harness appliesTo="agent" />);

    expect(screen.getByText(/narrows within it/)).toBeVisible();
    expect(screen.queryByText(/does not exist yet/)).toBeNull();
  });
});

describe("a connection nothing has probed", () => {
  /**
   * The Builder reads the tool list off the connection's last successful probe,
   * so a server nobody has checked has nothing to choose from. That is not the
   * same nothing as a search matching none of twenty-five, and one message for
   * both answered "No tool matches that" under an empty search box.
   */
  it("says why the list is empty, and where to fix it", () => {
    render(<Harness tools={[]} appliesTo="agent" />);

    expect(screen.getByText(/Nothing has checked this connection yet/)).toBeVisible();
    expect(screen.getByText(/MCP servers page/)).toBeVisible();
    expect(screen.queryByText("No tool matches that.")).toBeNull();
  });

  it("offers no search or select-all over a list of none", () => {
    render(<Harness tools={[]} />);

    expect(screen.queryByLabelText("Search tools…")).toBeNull();
    expect(screen.queryByRole("button", { name: "Select all" })).toBeNull();
  });
});

describe("whether evals believe the server's read-only mark", () => {
  const [search, fetch, upload] = TOOLS as [
    (typeof TOOLS)[number],
    (typeof TOOLS)[number],
    (typeof TOOLS)[number],
  ];
  const MARKED = [{ ...search, read_only: true }, { ...fetch, read_only: true }, upload];
  const trust = "Let evals call tools this server marks read-only and closed-world";

  it("is offered only where the connection carries the choice", () => {
    render(<Harness tools={MARKED} />);

    expect(screen.queryByRole("switch", { name: trust })).not.toBeInTheDocument();
  });

  it("says how many tools the belief would cover", () => {
    render(<Harness tools={MARKED} trustReadOnlyHints={false} />);

    expect(screen.getByRole("switch", { name: trust })).not.toBeChecked();
    expect(screen.getByText(/2 tools here claim to be read-only\./)).toBeInTheDocument();
  });

  it("is part of what Save sends, not a setting that takes effect alone", async () => {
    let latest: ToolPickerState | null = null;
    const onSave = vi.fn();
    render(
      <Harness
        tools={MARKED}
        trustReadOnlyHints={false}
        onSave={onSave}
        onState={(state) => (latest = state)}
      />,
    );

    await userEvent.click(screen.getByRole("switch", { name: trust }));

    expect(onSave).not.toHaveBeenCalled();
    expect(latest).toMatchObject({ trustReadOnlyHints: true });
  });
});

it("clears a search when a different connection is opened", async () => {
  const props = { setToolPicker: vi.fn(), submitting: false, onSave: vi.fn() };
  const state: ToolPickerState = {
    scope: "organization",
    name: "notion",
    connection: CONNECTION,
    tools: TOOLS,
    checked: new Set(),
    appliesTo: "connection",
  };
  const view = render(<McpToolPickerDialog {...props} toolPicker={state} />);
  await userEvent.type(screen.getByLabelText("Search tools…"), "fetch");
  expect(list()).toHaveLength(1);
  view.rerender(
    <McpToolPickerDialog
      {...props}
      toolPicker={{ ...state, connection: { ...CONNECTION, id: "other" } }}
    />,
  );
  expect(screen.getByLabelText("Search tools…")).toHaveValue("");
  expect(list()).toHaveLength(3);
});
it("links an unprobed server to its actual connection setup", async () => {
  const set = vi.fn();
  const state: ToolPickerState = {
    scope: "organization",
    name: "notion",
    connection: { ...CONNECTION, catalog_key: "notion/server" },
    tools: [],
    checked: new Set(),
    appliesTo: "connection",
  };
  render(
    <McpToolPickerDialog
      toolPicker={state}
      setToolPicker={set}
      submitting={false}
      onSave={vi.fn()}
    />,
  );
  const link = screen.getByRole("link", { name: /Check it on the MCP servers page/ });
  expect(link).toHaveAttribute("href", "/mcp-servers?server=notion%2Fserver");
  await userEvent.click(link);
  expect(set).toHaveBeenCalledWith(null);
});

it("keeps tool rows inert while their selection is being saved", async () => {
  const user = userEvent.setup();
  const onState = vi.fn();
  const onSave = vi.fn();
  render(<Harness submitting onState={onState} onSave={onSave} />);
  for (const checkbox of list()) expect(checkbox).toBeDisabled();
  await user.click(screen.getByText("notion-search"));
  expect(onState.mock.lastCall?.[0].checked).toEqual(new Set(TOOLS.map((tool) => tool.name)));
  expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
  expect(onSave).not.toHaveBeenCalled();
});
