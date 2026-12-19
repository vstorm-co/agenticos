import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import messages from "../../../messages/en.json";
import { PartialBadge } from "./partial-badge";
import type { PartialReason } from "@/types/runs";

const REASONS: PartialReason[] = ["request_limit", "tool_calls_limit", "goal_unmet", "unverified"];

describe("the partial badge", () => {
  it.each(REASONS)("says Partial and names why for %s", (reason) => {
    render(<PartialBadge reason={reason} status="completed" />);

    const badge = screen.getByText(messages.agents.runPartial);
    expect(badge).toBeVisible();
    expect(badge.closest("[title]")).toHaveAttribute(
      "title",
      messages.agents.partialReason[reason],
    );
  });

  it("draws nothing for a whole answer", () => {
    const { container } = render(<PartialBadge reason={null} status="completed" />);

    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing when the reason is absent, as on a run read before it existed", () => {
    const { container } = render(<PartialBadge status="completed" />);

    expect(container).toBeEmptyDOMElement();
  });

  it.each(["failed", "running", "budget_exceeded", "loop_stopped"])(
    "never draws on a run that is %s, whatever reason it carries",
    (status) => {
      const { container } = render(<PartialBadge reason="goal_unmet" status={status} />);

      expect(container).toBeEmptyDOMElement();
    },
  );

  it("draws where no status is known, because the reason alone is only ever stored on a completed run", () => {
    render(<PartialBadge reason="unverified" />);

    expect(screen.getByText(messages.agents.runPartial)).toBeVisible();
  });
});
