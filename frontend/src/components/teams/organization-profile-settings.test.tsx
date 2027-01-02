import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Organization } from "@/types";
import { OrganizationProfileSettings } from "./organization-profile-settings";

const patchOrg = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({ patchOrg, uploadAvatar: vi.fn() }),
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => true }),
  useOrganizations: () => ({ patchOrg, uploadAvatar: vi.fn() }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

const org = { id: "o", name: "Acme", slug: "acme", avatar_color: null } as Organization;
const field = () => screen.getByDisplayValue(/Acme/);

beforeEach(() => {
  vi.useFakeTimers();
  patchOrg.mockReset();
});
afterEach(() => vi.useRealTimers());

it("keeps a new name by itself once its owner stops typing", async () => {
  patchOrg.mockImplementation(
    () => new Promise((resolve) => setTimeout(() => resolve({ ...org, name: "Acme Labs" }), 50)),
  );
  render(<OrganizationProfileSettings org={org} />);
  fireEvent.change(field(), { target: { value: "Acme L" } });
  await act(() => vi.advanceTimersByTimeAsync(500));
  fireEvent.change(field(), { target: { value: "Acme Labs" } });
  await act(() => vi.advanceTimersByTimeAsync(500));
  expect(patchOrg).not.toHaveBeenCalled();
  await act(() => vi.advanceTimersByTimeAsync(420));
  await act(() => vi.advanceTimersByTimeAsync(80));
  expect(patchOrg).toHaveBeenCalledExactlyOnceWith("o", { name: "Acme Labs" }, { quiet: true });
  expect(screen.getByText("Saved")).toBeInTheDocument();
});

it("waits for the next edit after a refusal, and never keeps an empty name", async () => {
  patchOrg.mockResolvedValue(null);
  render(<OrganizationProfileSettings org={org} />);
  const input = field();
  fireEvent.change(input, { target: { value: "Acme Labs" } });
  await act(() => vi.advanceTimersByTimeAsync(3000));
  expect(patchOrg).toHaveBeenCalledOnce();
  expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: "  " } });
  await act(() => vi.advanceTimersByTimeAsync(3000));
  expect(patchOrg).toHaveBeenCalledOnce();
});
