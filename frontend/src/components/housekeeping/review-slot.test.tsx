import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ReviewSlot } from "./review-slot";

describe("ReviewSlot", () => {
  it("holds the row's Review menu where it has one", () => {
    render(
      <ReviewSlot>
        <button type="button">Review</button>
      </ReviewSlot>,
    );

    expect(screen.getByRole("button", { name: "Review" })).toBeVisible();
  });

  it("keeps the width with a stand-in nobody can reach where it has none", () => {
    const { container } = render(<ReviewSlot />);

    expect(screen.queryByRole("button")).toBeNull();
    const placeholder = container.querySelector("[data-slot='review-placeholder']");
    expect(placeholder).toHaveAttribute("aria-hidden", "true");
    expect(placeholder).toHaveAttribute("inert");
    expect(placeholder).toHaveTextContent("Review");
  });
});
