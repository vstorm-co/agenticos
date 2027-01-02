import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { DropdownMenu, DropdownMenuContent } from "@/components/ui/dropdown-menu";
import type { LatestReleaseResponse } from "@/lib/releases";

import { version } from "../../../package.json";
import { ConsoleVersionLine } from "./console-version";

const state = vi.hoisted(() => ({
  data: undefined as LatestReleaseResponse | undefined,
  user: { is_app_admin: true, role: "member" } as { is_app_admin: boolean; role: string } | null,
}));
const useReleaseUpdate = vi.hoisted(() => vi.fn(() => state));
vi.mock("@/hooks/use-release-update", () => ({ useReleaseUpdate }));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: (select: (store: { user: typeof state.user }) => unknown) => select(state),
}));

const releases = "https://github.com/vstorm-co/agenticos/releases";
const next = `${version.split(".")[0]}.${Number(version.split(".")[1]) + 1}.0`;
const menu = () =>
  render(
    <DropdownMenu open>
      <DropdownMenuContent>
        <ConsoleVersionLine />
      </DropdownMenuContent>
    </DropdownMenu>,
  );

beforeEach(() => {
  state.data = undefined;
  state.user = { is_app_admin: true, role: "member" };
  useReleaseUpdate.mockClear();
});

it.each([null, { is_app_admin: false, role: "owner" }])(
  "neither shows nor checks the version without deployment administration (%j)",
  (user) => {
    state.user = user;
    menu();
    expect(screen.queryByText(`Console version ${version}`)).toBeNull();
    expect(useReleaseUpdate).not.toHaveBeenCalled();
  },
);

it.each([null, { version, url: releases }, { version: "0.0.1", url: releases }])(
  "names the running version alone when nothing is newer (%j)",
  (latest) => {
    state.data = { latest };
    menu();
    expect(screen.getByText(`Console version ${version}`)).toBeVisible();
    expect(screen.queryByRole("menuitem")).toBeNull();
  },
);

it("links to a newer release above the running version", () => {
  state.data = { latest: { version: next, url: `${releases}/tag/v${next}` } };
  menu();
  expect(screen.getByRole("menuitem", { name: `Version ${next} is available` })).toHaveAttribute(
    "href",
    `${releases}/tag/v${next}`,
  );
  expect(screen.getByText(`Console version ${version}`)).toBeVisible();
});
