import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { UnattendedApprovalField } from "./unattended-approval-field";

describe("UnattendedApprovalField", () => {
  it("waits for a person when the agent never chose", () => {
    render(<UnattendedApprovalField value={undefined} onChange={vi.fn()} disabled={false} />);

    expect(screen.getByRole("switch")).toBeChecked();
  });

  it("switching it off lets unattended runs carry on, and on again waits", async () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <UnattendedApprovalField value="wait" onChange={onChange} disabled={false} />,
    );

    await userEvent.click(screen.getByRole("switch"));
    expect(onChange).toHaveBeenLastCalledWith("continue");

    rerender(<UnattendedApprovalField value="continue" onChange={onChange} disabled={false} />);
    expect(screen.getByRole("switch")).not.toBeChecked();
    await userEvent.click(screen.getByRole("switch"));
    expect(onChange).toHaveBeenLastCalledWith("wait");
  });
});
