import { describe, expect, it } from "vitest";
import { render, renderHook, screen } from "@testing-library/react";

import { AudienceChip, GroupsChip, useAudienceAccess, visibilityAccess } from "./audience-chip";

describe("access marks on resource rows", () => {
  it.each([
    ["org", ["Sales"], "Everyone · Sales"],
    ["org", [], "Everyone"],
    ["team", [], "Team"],
    ["team", ["HR"], "HR"],
    ["private", [], "Private"],
    [undefined, [], undefined],
  ] as const)("describes %s and %j", (visibility, groups, label) => {
    const { result } = renderHook(() => useAudienceAccess(visibility, [...groups]));
    expect(result.current?.label).toBe(label);
  });

  it("uses the private mark and label for unknown visibility", () => {
    const label = (key: string) => key;
    expect(visibilityAccess("legacy", label)).toEqual(visibilityAccess("private", label));
    expect(visibilityAccess("org", label).label).toBe("org");
  });
});

describe("who a card says a resource is for (#2072)", () => {
  it("only adds a department label to the picker when the resource has one", () => {
    const { container, rerender } = render(<GroupsChip groups={undefined} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<GroupsChip groups={[]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<GroupsChip groups={["HR", "Support", "IT"]} />);
    expect(screen.getByText("HR, Support +1")).toBeVisible();
  });

  it.each([
    [{ visibility: "org" }, "Everyone"],
    [{ visibility: "private", groups: ["Finance", "Sales"] }, "Finance, Sales"],
    [{ visibility: "private", groups: ["Finance", "Sales", "HR"] }, "Finance, Sales +1"],
    [{ visibility: "private" }, "Private"],
  ])("%o reads %s", (props, label) => {
    render(<AudienceChip {...props} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

describe("a resource for everyone that belongs to a department (#2124)", () => {
  it("names both, so grouping by the department still shows on the card", () => {
    render(<AudienceChip visibility="org" groups={["Finance"]} />);
    expect(screen.getByText("Everyone")).toBeInTheDocument();
    expect(screen.getByText("Finance")).toBeInTheDocument();
  });
});
