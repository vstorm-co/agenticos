import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PhoneResourceDetails, PhoneTableDetails } from "./phone-resource-details";

function view(editable: boolean) {
  const onEdit = vi.fn();
  const status = vi.fn(() => "Active");
  const source = { name: "Product updates", editable };
  render(
    <PhoneResourceDetails name={source.name} subtitle="GitHub" avatar={<span aria-hidden>G</span>}>
      <PhoneTableDetails
        row={source}
        columns={[
          { key: "name", header: "Name", cell: (row) => <strong>{row.name}</strong> },
          { key: "state", header: "Status", cell: status },
          {
            key: "actions",
            header: "Actions",
            align: "right",
            cell: (row) =>
              row.editable ? <button onClick={() => onEdit(row.name)}>Edit</button> : null,
          },
        ]}
      />
    </PhoneResourceDetails>,
  );
  return { onEdit, status };
}

describe("PhoneResourceDetails", () => {
  it("only mounts details after a tap and returns focus to the same resource", async () => {
    const user = userEvent.setup();
    const { onEdit, status } = view(true);
    const open = screen.getByRole("button", { name: "Product updates" });
    expect(open).toHaveAttribute("aria-haspopup", "dialog");
    expect(open).toHaveAccessibleDescription(/GitHub/);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(status).not.toHaveBeenCalled();

    await user.click(open);
    const sheet = within(screen.getByRole("dialog", { name: /Product updates/ }));
    expect(sheet.getByText("Active")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Edit" }));
    expect(onEdit).toHaveBeenCalledWith("Product updates");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(open).toHaveFocus();
  });

  it("omits the actions section when the source has no actions", async () => {
    const user = userEvent.setup();
    view(false);
    await user.click(screen.getByRole("button", { name: "Product updates" }));
    expect(screen.getByText("Status")).toBeVisible();
    expect(screen.queryByText("Actions")).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });
});
