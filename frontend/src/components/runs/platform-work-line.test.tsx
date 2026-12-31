import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PlatformWorkLine } from "./platform-work-line";
import type { RunsLeftOut } from "@/types/runs";

/**
 * When the line is there at all. What it says, and what a press does to the list below,
 * is held on the page in `platform-work.integration.test.tsx`.
 */
const NOTHING: RunsLeftOut = { run_count: 0, cost_usd: "0.000000", partial_run_count: 0 };
const SOME: RunsLeftOut = { run_count: 2, cost_usd: "0.420000", partial_run_count: 0 };

function line(props: { leftOut?: RunsLeftOut | null; waiting?: boolean; loading: boolean }) {
  return (
    <PlatformWorkLine
      shown={false}
      leftOut={undefined}
      waiting={false}
      isStale={false}
      onShownChange={vi.fn()}
      {...props}
    />
  );
}

describe("the line about platform work", () => {
  it("has its place while the first answer is on its way, and gives it back unused", () => {
    const { container, rerender } = render(line({ loading: true }));

    expect(container.firstElementChild).toHaveClass("min-h-4", "touch:min-h-11");
    expect(container).toHaveTextContent("");
    expect(screen.queryByRole("button")).toBeNull();

    rerender(line({ loading: false, leftOut: NOTHING }));
    expect(container).toBeEmptyDOMElement();
    // With nothing left out, a row that waits contradicts nothing.
    rerender(line({ loading: false, leftOut: NOTHING, waiting: true }));
    expect(container).toBeEmptyDOMElement();
  });

  it("fills that place, and says aloud what changes in it", () => {
    const { container, rerender } = render(line({ loading: true }));
    const place = container.firstElementChild;

    rerender(line({ loading: false, leftOut: SOME }));

    expect(container.firstElementChild).toBe(place);
    expect(screen.getByText(/are left out: 2 runs/)).toHaveAttribute("aria-live", "polite");
  });

  it("is not there when a list could not be read", () => {
    const { container } = render(line({ loading: false }));

    expect(container).toBeEmptyDOMElement();
  });
});
