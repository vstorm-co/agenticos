import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PageNotFound, ResourceUnavailable } from "./resource-unavailable";

const state = vi.hoisted(() => ({ organizations: [] as { id: string }[] }));
const back = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: state.organizations }),
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ back }) }));

describe("ResourceUnavailable", () => {
  it("keeps the tenant hint and retry together with the way back", () => {
    state.organizations = [{ id: "one" }, { id: "two" }];
    const retry = vi.fn();
    const { container } = render(
      <ResourceUnavailable
        back="/agents"
        label="Back to agents"
        retry={{ label: "Try again", onClick: retry }}
      />,
    );
    expect(container.firstElementChild).toContainElement(
      screen.getByText(/switch to it in the organization menu/),
    );
    expect(container.firstElementChild).toContainElement(
      screen.getByRole("button", { name: "Try again" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it.each([1, 2])(
    "offers an organization hint only when another organization exists (%s)",
    (count) => {
      state.organizations = Array.from({ length: count }, (_, index) => ({ id: String(index) }));
      render(<ResourceUnavailable back="/agents" label="Back to agents" />);
      expect(screen.getByRole("link", { name: "Back to agents" })).toHaveAttribute(
        "href",
        "/agents",
      );
      expect(screen.queryByText(/switch to it in the organization menu/)).toBe(
        count > 1 ? screen.getByText(/switch to it in the organization menu/) : null,
      );
    },
  );

  it("puts the tenant hint above the way back, not under it", () => {
    state.organizations = [{ id: "one" }, { id: "two" }];
    render(<ResourceUnavailable back="/agents" label="Back to agents" />);
    const hint = screen.getByText(/switch to it in the organization menu/);
    const link = screen.getByRole("link", { name: "Back to agents" });
    expect(hint.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("PageNotFound", () => {
  it("leads back to Overview, by the sidebar's name for it, or back a step", () => {
    render(<PageNotFound />);
    expect(screen.getByText("Page not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/dashboard");
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    expect(back).toHaveBeenCalledOnce();
  });
});
