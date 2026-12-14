import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { version } from "../../../package.json";
import type { LatestReleaseResponse } from "@/lib/releases";
import { ConsoleVersion, ConsoleVersionLine } from "./console-version";

const state = vi.hoisted(() => ({
  data: undefined as LatestReleaseResponse | undefined,
  user: { is_app_admin: true, role: "member" } as { is_app_admin: boolean; role: string } | null,
}));
const useReleaseUpdate = vi.hoisted(() => vi.fn(() => state));
vi.mock("@/hooks/use-release-update", () => ({ useReleaseUpdate }));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: (select: (store: { user: typeof state.user }) => unknown) => select(state),
}));
beforeEach(() => {
  state.data = undefined;
  state.user = { is_app_admin: true, role: "member" };
  useReleaseUpdate.mockClear();
});
const next = `${version.split(".")[0]}.${Number(version.split(".")[1]) + 1}.0`;
it.each([null, { is_app_admin: false, role: "member" }, { is_app_admin: false, role: "owner" }])(
  "does not display or check for deployment updates without deployment administration (%j)",
  (user) => {
    state.user = user;
    state.data = {
      latest: { version: next, url: "https://github.com/vstorm-co/agenticos/releases" },
    };
    const { container, rerender } = render(<ConsoleVersion />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ConsoleVersion collapsed />);
    expect(container).toBeEmptyDOMElement();
    expect(useReleaseUpdate).not.toHaveBeenCalled();
  },
);
it.each([false, true])(
  "leaves the column empty without an update; the number is in the account menu (collapsed=%s)",
  (collapsed) => {
    const { container } = render(<ConsoleVersion collapsed={collapsed} />);
    expect(container).toBeEmptyDOMElement();
  },
);
it("names the running version in the account menu, for an operator only", () => {
  const { container, rerender } = render(<ConsoleVersionLine />);
  expect(screen.getByText(`Console version ${version}`)).toBeInTheDocument();
  state.user = { is_app_admin: false, role: "owner" };
  rerender(<ConsoleVersionLine />);
  expect(container).toBeEmptyDOMElement();
});
it.each([
  null,
  { version, url: "https://github.com/vstorm-co/agenticos/releases" },
  { version: "0.0.1", url: "https://github.com/vstorm-co/agenticos/releases" },
])("does not flag an absent, equal or older release", (latest) => {
  state.data = { latest };
  render(<ConsoleVersion />);
  expect(screen.queryByRole("button")).toBeNull();
});
it.each([false, true])(
  "opens update information from the highlighted version (collapsed=%s)",
  async (collapsed) => {
    state.data = {
      latest: {
        version: next,
        url: `https://github.com/vstorm-co/agenticos/releases/tag/v${next}`,
      },
    };
    render(<ConsoleVersion collapsed={collapsed} />);
    const button = screen.getByRole("button", { name: `Version ${next} is available` });
    // The rail draws an arrow in the version's place; its tooltip still names it.
    if (collapsed) expect(button).toHaveAttribute("title", expect.stringContaining(version));
    else expect(button).toHaveTextContent(`v${version}`);
    expect(screen.getByRole("status")).toHaveTextContent(`Version ${next} is available`);
    await userEvent.click(button);
    expect(screen.getByRole("heading", { name: "Update available" })).toBeVisible();
    expect(
      screen.getByText(`You are using ${version}. AgenticOS ${next} is available.`),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "View release" })).toHaveAttribute(
      "href",
      `https://github.com/vstorm-co/agenticos/releases/tag/v${next}`,
    );
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("link", { name: "View release" })).toBeNull();
    expect(button).toHaveFocus();
  },
);
