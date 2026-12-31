import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import { CopyIcon } from "./copy-icon";

it("keeps one drawing on the button while the tick takes the sheets' place", () => {
  const { container, rerender } = render(<CopyIcon copied={false} className="size-3" />);
  const icon = container.querySelector("svg");
  expect(icon).toHaveClass("size-3");
  expect(icon).toHaveAttribute("aria-hidden", "true");
  expect(icon).not.toHaveAttribute("data-copied");
  rerender(<CopyIcon copied className="size-3" />);
  expect(container.querySelector("svg")).toBe(icon);
  expect(icon).toHaveAttribute("data-copied", "true");
});
