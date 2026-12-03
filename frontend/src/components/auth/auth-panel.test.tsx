import { readFileSync } from "node:fs";
import { join } from "node:path";

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import messages from "../../../messages/en.json";
import { AuthPanel } from "./auth-panel";

describe("AuthPanel", () => {
  it("draws the services around the mark, with their events and the caption", () => {
    const { container } = render(<AuthPanel />);

    // Decoration only: the form beside it is the page's one task.
    expect(container.querySelector("aside")).toHaveAttribute("aria-hidden", "true");
    for (const event of Object.values(messages.pages.auth.panelEvents)) {
      expect(screen.getByText(event)).toBeInTheDocument();
    }
    expect(screen.getByText(messages.pages.auth.panelTitle)).toBeInTheDocument();
    // Six service tiles, each its own mark, and a connector to each.
    expect(container.querySelectorAll("line")).toHaveLength(6);
  });

  it("keeps the full brand table off the sign-in page (#955)", () => {
    // The panel's marks come from the small auth table; the 89-mark one would
    // put every brand on the sign-in page's critical path.
    const source = readFileSync(join(process.cwd(), "src/components/auth/auth-panel.tsx"), "utf8");

    expect(source).not.toMatch(/brand-icon|brand-glyphs\.generated/);
  });
});
