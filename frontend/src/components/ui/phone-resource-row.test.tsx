import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Building2, Lock, Users } from "lucide-react";
import { describe, expect, it, vi } from "vitest";

import { PhoneResourceRow } from "./phone-resource-row";

describe("PhoneResourceRow", () => {
  it("provides a distinguishing subtitle without changing the action name", () => {
    render(
      <PhoneResourceRow
        name="Alex"
        avatar={<span aria-hidden>A</span>}
        subtitle="alex@example.com"
        onOpen={vi.fn()}
      />,
    );
    const row = screen.getByRole("button", { name: "Alex" });
    expect(row).toHaveAccessibleDescription(/alex@example.com/);
    expect(within(row).getByText("alex@example.com")).toBeVisible();
  });

  it("keeps a second detail whole and apart from the first", () => {
    render(
      <PhoneResourceRow
        name="Morning digest"
        avatar={<span aria-hidden>M</span>}
        subtitle="Paused"
        detail="Owner: Ana Reyes"
        onOpen={vi.fn()}
      />,
    );
    const row = screen.getByRole("button", { name: "Morning digest" });
    expect(row).toHaveAccessibleDescription(/Paused Owner: Ana Reyes$/);
    expect(within(row).getByText("Paused")).toBeVisible();
    expect(within(row).getByText("Owner: Ana Reyes")).toBeVisible();
  });

  it.each([
    { icon: Lock, label: "Private" },
    { icon: Users, label: "Product team" },
    { icon: Building2, label: "Organization" },
  ])("puts $label on the avatar and keeps a single navigation target", (access) => {
    render(
      <PhoneResourceRow
        name="Roadmap"
        href="/projects/roadmap"
        avatar={<span aria-hidden>R</span>}
        access={access}
      />,
    );
    const row = screen.getByRole("link", { name: "Roadmap" });
    expect(row).toHaveAttribute("href", "/projects/roadmap");
    expect(row).toHaveAccessibleDescription(new RegExp(access.label));
    expect(within(row).getByRole("img", { name: access.label })).toBeInTheDocument();
    expect(row).not.toHaveTextContent(access.label);
    expect(row.querySelector(".lucide-chevron-right")).toHaveAttribute("aria-hidden", "true");
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("keeps the secondary actions independent from opening a resource", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    const secondary = vi.fn();
    render(
      <PhoneResourceRow
        name="File"
        avatar={<span>F</span>}
        onOpen={open}
        actions={
          <button type="button" onClick={secondary}>
            Add
          </button>
        }
      />,
    );
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(secondary).toHaveBeenCalledOnce();
    expect(open).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "File" }));
    expect(open).toHaveBeenCalledOnce();
  });
});
