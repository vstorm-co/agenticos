import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ToolBudgetsEditor, type ToolChoice } from "./tool-budgets-editor";

const CHOICES: ToolChoice[] = [
  { id: "web_search.search", label: "Web search · search" },
  { id: "sandbox.run_command", label: "Sandbox · run_command" },
  { id: "email.send", label: "Email · send" },
];

function show(
  value: Record<string, number> | undefined,
  {
    choices = CHOICES,
    disabled = false,
  }: { choices?: readonly ToolChoice[]; disabled?: boolean } = {},
) {
  const onChange = vi.fn();
  render(
    <ToolBudgetsEditor
      id="run_limits-per_tool"
      value={value}
      choices={choices}
      disabled={disabled}
      onChange={onChange}
    />,
  );
  return onChange;
}

describe("the per-tool budget editor", () => {
  it("lists each budget by the tool's name, with its number", () => {
    show({ "email.send": 3 });

    const row = screen.getByRole("listitem");
    expect(within(row).getByText("Email · send")).toBeVisible();
    expect(within(row).getByRole("spinbutton")).toHaveValue(3);
  });

  it("says so when no tool has a budget", () => {
    show(undefined);

    expect(screen.queryByRole("listitem")).toBeNull();
    expect(screen.getByText("No tool has its own limit.")).toBeVisible();
  });

  it("adds a budget keyed by the tool's stable id, not its label", async () => {
    const onChange = show({ "email.send": 3 });

    await userEvent.click(screen.getByRole("combobox", { name: "Tool" }));
    await userEvent.click(await screen.findByRole("option", { name: "Sandbox · run_command" }));
    fireEvent.change(screen.getByRole("spinbutton", { name: "Most calls" }), {
      target: { value: "5" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Add limit" }));

    expect(onChange).toHaveBeenLastCalledWith({ "email.send": 3, "sandbox.run_command": 5 });
  });

  it("offers only the tools that have no budget yet", async () => {
    show({ "email.send": 3 });

    await userEvent.click(screen.getByRole("combobox", { name: "Tool" }));

    expect(await screen.findByRole("option", { name: "Web search · search" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "Email · send" })).toBeNull();
  });

  it("changes a number in place", () => {
    const onChange = show({ "email.send": 3 });

    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "8" } });

    expect(onChange).toHaveBeenLastCalledWith({ "email.send": 8 });
  });

  it("refuses a number below one, which the server would refuse at publish", () => {
    const onChange = show({ "email.send": 3 });

    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "0" } });

    // Not kept at 3: the form would save a limit the field no longer shows.
    expect(onChange).toHaveBeenLastCalledWith(undefined);
    expect(screen.getByRole("spinbutton")).toHaveValue(0);
    expect(screen.getByRole("spinbutton")).toBeInvalid();
    expect(screen.getByText("A limit must be a whole number of at least 1.")).toBeVisible();
  });

  it("drops a cleared entry from the value and keeps the others", () => {
    const onChange = show({ "email.send": 3, "web_search.search": 6 });

    fireEvent.change(screen.getAllByRole("spinbutton")[0]!, { target: { value: "" } });

    expect(onChange).toHaveBeenLastCalledWith({ "web_search.search": 6 });
    expect(screen.getAllByRole("spinbutton")[0]).toHaveValue(null);
    expect(screen.getByText("A limit must be a whole number of at least 1.")).toBeVisible();
  });

  it("clears the error and sends the number once the entry is valid again", () => {
    const onChange = show({ "email.send": 3, "web_search.search": 6 });
    const field = screen.getAllByRole("spinbutton")[0]!;

    fireEvent.change(field, { target: { value: "" } });
    fireEvent.change(field, { target: { value: "9" } });

    expect(onChange).toHaveBeenLastCalledWith({ "email.send": 9, "web_search.search": 6 });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("removes an entry that is being typed as invalid, error and all", async () => {
    const onChange = show({ "email.send": 3, "web_search.search": 6 });

    fireEvent.change(screen.getAllByRole("spinbutton")[0]!, { target: { value: "0" } });
    await userEvent.click(screen.getByRole("button", { name: "Remove limit for Email · send" }));

    expect(onChange).toHaveBeenLastCalledWith({ "web_search.search": 6 });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("removes a budget, and sends nothing at all when the last one goes", async () => {
    const onChange = show({ "email.send": 3 });

    await userEvent.click(screen.getByRole("button", { name: "Remove limit for Email · send" }));

    expect(onChange).toHaveBeenLastCalledWith(undefined);
  });

  it("keeps the other budgets when one is removed", async () => {
    const onChange = show({ "email.send": 3, "web_search.search": 6 });

    await userEvent.click(screen.getByRole("button", { name: "Remove limit for Email · send" }));

    expect(onChange).toHaveBeenLastCalledWith({ "web_search.search": 6 });
  });

  it("keeps a budget for a tool the agent no longer has, under its raw id", () => {
    const onChange = show({ "gone.tool": 2 });

    expect(screen.getByText("gone.tool")).toBeVisible();
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "4" } });
    expect(onChange).toHaveBeenLastCalledWith({ "gone.tool": 4 });
  });

  it("changes nothing when read-only", () => {
    show({ "email.send": 3 }, { disabled: true });

    expect(screen.getByRole("spinbutton")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add limit" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove limit for Email · send" })).toBeDisabled();
  });
});
