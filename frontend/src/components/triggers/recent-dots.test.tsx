import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { RecentDots } from "./recent-dots";

it("draws one dot for each activation, and says how many failed", () => {
  const { container } = render(<RecentDots outcomes={["ok", "failed", "skipped", "open"]} />);
  expect(screen.getByRole("img", { name: "Last 4 runs, 1 failed" })).toBeVisible();
  expect(
    [...container.querySelectorAll("[data-outcome]")].map((dot) =>
      dot.getAttribute("data-outcome"),
    ),
  ).toEqual(["ok", "failed", "skipped", "open"]);
});

it("draws nothing for a routine that never fired", () => {
  expect(render(<RecentDots outcomes={[]} />).container).toBeEmptyDOMElement();
});
