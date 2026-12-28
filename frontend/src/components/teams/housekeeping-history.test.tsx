import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HousekeepingHistory } from "./housekeeping-history";

const state = vi.hoisted(() => ({ settings: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => perm === "org:settings" && state.settings }),
}));

const MORE = "More information";

beforeEach(() => {
  state.settings = true;
});

describe("the housekeeping history in Settings", () => {
  it("sends whoever reads everything to the Housekeeping page's History tab", async () => {
    render(<HousekeepingHistory />);

    expect(screen.getByRole("link", { name: "Open history" })).toHaveAttribute(
      "href",
      "/housekeeping?tab=history",
    );
    await userEvent.click(screen.getByRole("button", { name: MORE }));
    expect(await screen.findByText(/settings, keeps, what it paused/)).toBeInTheDocument();
  });

  it("tells a member it holds their own part", async () => {
    state.settings = false;
    render(<HousekeepingHistory />);

    await userEvent.click(screen.getByRole("button", { name: MORE }));
    expect(
      await screen.findByText(/What you decided and did about housekeeping/),
    ).toBeInTheDocument();
  });
});
