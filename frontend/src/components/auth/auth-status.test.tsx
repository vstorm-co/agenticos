import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AuthStatus } from "./auth-status";

describe("AuthStatus", () => {
  it("shows the heading alone while a link is being checked", () => {
    const { container } = render(<AuthStatus tone="working" heading="Confirming" />);

    expect(screen.getByRole("status")).toHaveTextContent("Confirming");
    expect(container.querySelector("svg")).not.toBeNull();
    expect(container.querySelector("p")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("asks a question with no icon, its sentence and its actions", () => {
    const { container } = render(
      <AuthStatus heading="Cancel the change?" actions={<button type="button">Cancel</button>}>
        The link works once.
      </AuthStatus>,
    );

    expect(container.querySelector("svg")).toBeNull();
    expect(screen.getByText("The link works once.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeVisible();
  });
});
