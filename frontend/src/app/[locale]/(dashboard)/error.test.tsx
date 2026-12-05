import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import DashboardError from "./error";

it("shows a decorative Blobby and lets the reader retry the failed view", async () => {
  const reset = vi.fn();
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  const error = Object.assign(new Error("Fixture route failure"), { digest: "example-id" });
  try {
    render(<DashboardError error={error} reset={reset} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("This section failed to load");
    expect(alert).toHaveTextContent("example-id");
    expect(within(alert).getByAltText("")).toHaveAttribute(
      "src",
      expect.stringMatching(/^data:image\/svg\+xml,/),
    );
    expect(within(alert).queryByRole("img")).not.toBeInTheDocument();

    await userEvent.tab();
    expect(within(alert).getByRole("button", { name: "Try again" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(reset).toHaveBeenCalledOnce();
    expect(log).toHaveBeenCalledWith("Dashboard error:", error);
  } finally {
    log.mockRestore();
  }
});
