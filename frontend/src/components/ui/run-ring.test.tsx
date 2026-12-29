import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import { RunRing } from "./run-ring";

it("is running until it is done", () => {
  const { container, rerender } = render(<RunRing />);
  expect(container.firstChild).toHaveAttribute("data-run-ring", "running");
  rerender(<RunRing done />);
  expect(container.firstChild).toHaveAttribute("data-run-ring", "done");
});
