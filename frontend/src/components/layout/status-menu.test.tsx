import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useState } from "react";
import { StatusMenu } from "./status-menu";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ApiError } from "@/lib/api-client";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

const http = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn(), patch: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: http,
}));
const toast = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));

function Status({ onCustom }: { onCustom: () => void }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <StatusMenu
      userId="me"
      onCustom={onCustom}
      expanded={expanded}
      toggle={() => setExpanded(!expanded)}
    />
  );
}

const ME: User = { id: "me", email: "me@example.com", is_active: true, created_at: "2026-01-01" };
/** A quarter past ten on the day of the tests, on the person's own clock. */
const NOW = new Date(2026, 11, 9, 10, 15);

function presence(state: Record<string, unknown>) {
  http.get.mockImplementation(async (path: string) =>
    path === "/me/permissions" ? { permissions: [] } : { items: [{ user_id: "me", ...state }] },
  );
}

/** The account menu; `closing` lets it close on a choice, as the real one does. */
function draw(onCustom = vi.fn(), { closing = false } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <DropdownMenu {...(closing ? { defaultOpen: true } : { open: true })}>
        <DropdownMenuTrigger>account</DropdownMenuTrigger>
        <DropdownMenuContent>
          <Status onCustom={onCustom} />
        </DropdownMenuContent>
      </DropdownMenu>
    </QueryClientProvider>,
  );
  return onCustom;
}

async function openStatus() {
  await userEvent.click(screen.getByRole("menuitem", { name: /^Status/ }));
}

beforeEach(() => {
  layout.phone = false;
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "me", user: ME });
  presence({ state: "available" });
  http.put.mockImplementation(async (_path: string, body: Record<string, unknown>) => ({
    user_id: "me",
    ...body,
  }));
});

afterEach(() => vi.useRealTimers());

describe("StatusMenu", () => {
  it("expands status choices inside the phone menu and opens the custom dialog", async () => {
    layout.phone = true;
    const custom = draw();
    await openStatus();
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.getByRole("menuitem", { name: /^Status/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("menuitem", { name: "Focus for an hour" })).toBeVisible();
    await userEvent.click(screen.getByRole("menuitem", { name: /^Custom/ }));
    expect(custom).toHaveBeenCalledOnce();
  });

  it("shows what colleagues see now beside its name", async () => {
    presence({ state: "focus", until: new Date(2026, 11, 9, 14, 0).toISOString(), text: null });
    draw();

    await waitFor(() =>
      expect(screen.getByRole("menuitem", { name: /^Status/ })).toHaveTextContent(
        /Focus until 2:00\sPM/,
      ),
    );
  });

  it.each([
    ["Focus for an hour", "focus", new Date(2026, 11, 9, 11, 15)],
    [/^Away until 9:00\sAM tomorrow$/, "away", new Date(2026, 11, 10, 9, 0)],
  ])("sets %s in one click", async (name, state, until) => {
    draw();
    await openStatus();

    await userEvent.click(await screen.findByRole("menuitem", { name }));

    await waitFor(() =>
      expect(http.put).toHaveBeenCalledWith("/me/status", {
        state,
        until: until.toISOString(),
        text: null,
      }),
    );
  });

  it("opens the custom status for the rest", async () => {
    const onCustom = draw();
    await openStatus();

    await userEvent.click(await screen.findByRole("menuitem", { name: "Custom…" }));
    expect(screen.queryByRole("menuitem", { name: /^Focus until/ })).not.toBeInTheDocument();

    expect(onCustom).toHaveBeenCalledOnce();
  });

  it("offers to clear a status only while one is set", async () => {
    draw();
    await openStatus();
    await screen.findByRole("menuitem", { name: "Custom…" });

    expect(screen.queryByRole("menuitem", { name: "Clear status" })).not.toBeInTheDocument();
  });

  it("clears the status that is set", async () => {
    presence({ state: "away", until: new Date(2026, 11, 12, 9, 0).toISOString(), text: null });
    http.delete.mockResolvedValue(undefined);
    draw();
    await waitFor(() =>
      expect(screen.getByRole("menuitem", { name: /^Status/ })).toHaveTextContent(/Away/),
    );
    await openStatus();

    await userEvent.click(await screen.findByRole("menuitem", { name: "Clear status" }));

    await waitFor(() => expect(http.delete).toHaveBeenCalledWith("/me/status"));
  });

  // The menu closes on a choice and takes the submenu with it, before the
  // request answers: a callback given to `mutate` dies with it (Codex on #3945).
  it("says when the status could not be changed, after the menu has closed", async () => {
    http.put.mockRejectedValue(new ApiError(500, "Internal error"));
    draw(vi.fn(), { closing: true });
    await openStatus();

    await userEvent.click(await screen.findByRole("menuitem", { name: "Focus for an hour" }));

    expect(screen.queryByRole("menuitem", { name: /^Status/ })).not.toBeInTheDocument();
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Could not change your status.", expect.anything()),
    );
  });

  it("says when the status could not be cleared, after the menu has closed", async () => {
    presence({ state: "away", until: new Date(2026, 11, 12, 9, 0).toISOString(), text: null });
    http.delete.mockRejectedValue(new ApiError(500, "Internal error"));
    draw(vi.fn(), { closing: true });
    await waitFor(() =>
      expect(screen.getByRole("menuitem", { name: /^Status/ })).toHaveTextContent(/Away/),
    );
    await openStatus();

    await userEvent.click(await screen.findByRole("menuitem", { name: "Clear status" }));

    expect(screen.queryByRole("menuitem", { name: /^Status/ })).not.toBeInTheDocument();
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Could not change your status.", expect.anything()),
    );
  });

  it("lets the person stop sharing their meetings", async () => {
    useAuthStore.setState({ user: { ...ME, calendar_presence: true } });
    http.patch.mockImplementation(async (_path: string, body: Partial<User>) => ({
      ...ME,
      ...body,
    }));
    draw();
    await openStatus();

    const meetings = await screen.findByRole("menuitemcheckbox", {
      name: "Show meetings from my calendar",
    });
    expect(meetings).toBeChecked();
    await userEvent.click(meetings);

    await waitFor(() =>
      expect(http.patch).toHaveBeenCalledWith("/users/me", { calendar_presence: false }),
    );
    await waitFor(() => expect(useAuthStore.getState().user?.calendar_presence).toBe(false));
  });

  it("starts with sharing off when the account omits the preference", async () => {
    http.patch.mockResolvedValueOnce({ ...ME, calendar_presence: true });
    draw();
    await openStatus();

    expect(
      await screen.findByRole("menuitemcheckbox", { name: "Show meetings from my calendar" }),
    ).not.toBeChecked();
    await userEvent.click(
      screen.getByRole("menuitemcheckbox", { name: "Show meetings from my calendar" }),
    );
    await waitFor(() =>
      expect(http.patch).toHaveBeenCalledWith("/users/me", { calendar_presence: true }),
    );
    await waitFor(() => expect(useAuthStore.getState().user?.calendar_presence).toBe(true));
    expect(http.get.mock.calls.filter(([url]) => url === "/me/status").length).toBeGreaterThan(1);
  });

  it("says when the calendar switch could not be changed", async () => {
    http.patch.mockRejectedValue(new ApiError(500, "Internal error"));
    draw();
    await openStatus();

    await userEvent.click(
      await screen.findByRole("menuitemcheckbox", { name: "Show meetings from my calendar" }),
    );

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Could not change your status.", expect.anything()),
    );
  });

  it("is not offered before an organization is chosen", () => {
    useOrgStore.setState({ activeOrgId: null });
    draw();

    expect(screen.queryByRole("menuitem", { name: /^Status/ })).not.toBeInTheDocument();
  });
});
