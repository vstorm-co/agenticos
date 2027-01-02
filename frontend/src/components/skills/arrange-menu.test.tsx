import userEvent from "@testing-library/user-event";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ArrangeMenu, parseArrangement } from "./arrange-menu";

describe("parseArrangement", () => {
  it("reads the arrangement an address names", () => {
    expect(parseArrangement("origin")).toBe("origin");
    expect(parseArrangement("category")).toBe("category");
    expect(parseArrangement("none")).toBe("none");
  });

  it("falls back to the plain grid for no arrangement or one it does not know", () => {
    expect(parseArrangement(null)).toBe("none");
    expect(parseArrangement("folder")).toBe("none");
  });
});

describe("ArrangeMenu", () => {
  it("names the current layout and offers every other", async () => {
    const onChange = vi.fn();
    render(<ArrangeMenu value="agent" onChange={onChange} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Arrange by" }));
    expect(screen.getByRole("option", { name: "By agent" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getAllByRole("option").map((item) => item.textContent)).toEqual([
      "By agent",
      "By origin",
      "By category",
      "No sections",
    ]);

    await userEvent.click(screen.getByRole("option", { name: "By origin" }));
    expect(onChange).toHaveBeenCalledWith("origin");
  });
});
