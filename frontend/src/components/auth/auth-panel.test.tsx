import { readFileSync } from "node:fs";
import { join } from "node:path";

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import messages from "../../../messages/en.json";
import { AuthPanel } from "./auth-panel";

describe("AuthPanel", () => {
  it("shows an agent answering in Slack and its refund waiting for approval, under the caption", () => {
    const { container } = render(<AuthPanel />);

    // Decoration only: the form beside it is the page's one task.
    expect(container.querySelector("aside")).toHaveAttribute("aria-hidden", "true");
    for (const line of Object.values(messages.pages.auth.panelArt)) {
      expect(screen.getByText(line)).toBeInTheDocument();
    }
    expect(screen.getByText("#support")).toBeInTheDocument();
    expect(screen.getByText(messages.pages.auth.panelTitle)).toBeInTheDocument();
    // The agent is live: the same ring its card wears in the console.
    expect(container.querySelector('[data-status-ring="live"]')).not.toBeNull();
  });

  it("keeps the full brand table off the sign-in page (#955)", () => {
    // The panel's marks come from the small auth table; the 89-mark one would
    // put every brand on the sign-in page's critical path.
    const source = readFileSync(join(process.cwd(), "src/components/auth/auth-panel.tsx"), "utf8");

    expect(source).not.toMatch(/brand-icon|brand-glyphs\.generated/);
  });
});
