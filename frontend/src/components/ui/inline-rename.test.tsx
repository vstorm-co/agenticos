import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import { InlineRename } from "./inline-rename";

function Renamable({
  onRename,
  editing,
}: {
  onRename: (name: string) => Promise<unknown>;
  editing?: boolean;
}) {
  const [name, setName] = useState("Orders");
  return (
    <h1>
      <InlineRename
        value={name}
        maxLength={64}
        editing={editing}
        onRename={async (next) => {
          await onRename(next);
          setName(next);
        }}
      />
    </h1>
  );
}

describe("InlineRename", () => {
  it("leaves the heading named by the name, with Rename as the button's description", () => {
    render(<Renamable onRename={vi.fn()} />);

    expect(screen.getByRole("heading", { name: "Orders" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Orders" })).toHaveAccessibleDescription("Rename");
  });

  it("saves the trimmed name on Enter and shows it", async () => {
    const onRename = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<Renamable onRename={onRename} />);

    await user.click(screen.getByRole("button", { name: "Orders" }));
    const field = screen.getByRole("textbox", { name: "Rename Orders" });
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute("maxlength", "64");
    await user.clear(field);
    await user.type(field, "  Invoices  {Enter}");

    expect(onRename).toHaveBeenCalledExactlyOnceWith("Invoices");
    expect(await screen.findByRole("heading", { name: "Invoices" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("puts the name back on Escape without saving", async () => {
    const onRename = vi.fn();
    const user = userEvent.setup();
    render(<Renamable onRename={onRename} />);

    await user.click(screen.getByRole("button", { name: "Orders" }));
    await user.type(screen.getByRole("textbox"), " draft{Escape}");

    expect(onRename).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Orders" })).toBeInTheDocument();
  });

  it("saves when the field is left, and closes without a write when nothing changed", async () => {
    const onRename = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(
      <>
        <Renamable onRename={onRename} />
        <button type="button">elsewhere</button>
      </>,
    );

    await user.click(screen.getByRole("button", { name: "Orders" }));
    await user.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(onRename).not.toHaveBeenCalled();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Orders" }));
    await user.type(screen.getByRole("textbox"), " 2026");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(onRename).toHaveBeenCalledExactlyOnceWith("Orders 2026");
  });

  it("keeps the attempt open under the server's refusal, and does not resend it on leaving", async () => {
    const onRename = vi
      .fn()
      .mockRejectedValue(
        new ApiError(409, "A table named 'Invoices' already exists. Choose a different name."),
      );
    const user = userEvent.setup();
    render(
      <>
        <Renamable onRename={onRename} />
        <button type="button">elsewhere</button>
      </>,
    );

    await user.click(screen.getByRole("button", { name: "Orders" }));
    const field = screen.getByRole("textbox");
    await user.clear(field);
    await user.type(field, "Invoices{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A table named 'Invoices' already exists. Choose a different name.",
    );
    expect(field).toHaveValue("Invoices");
    expect(field).toHaveAttribute("aria-invalid", "true");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(onRename).toHaveBeenCalledOnce();

    // Typing clears the refusal; the next attempt goes to the server again.
    await user.type(field, "!{Enter}");
    expect(onRename).toHaveBeenLastCalledWith("Invoices!");
  });

  it("opens as a field when the caller says so, from the name as it is", () => {
    render(<Renamable onRename={vi.fn()} editing />);

    expect(screen.getByRole("textbox", { name: "Rename Orders" })).toHaveValue("Orders");
  });
});
