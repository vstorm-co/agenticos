import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingKeep } from "@/lib/housekeeping-api";
import { KeptBadge } from "./kept-badge";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: { id: string } }) => unknown) =>
    select({ user: { id: "me" } }),
}));

function keep(overrides: Partial<HousekeepingKeep> = {}): HousekeepingKeep {
  return {
    id: "k1",
    resource_type: "agent",
    resource_id: "a1",
    reason: "seasonal",
    note: null,
    expires_at: "2027-03-10T12:00:00Z",
    created_at: "2026-12-10T00:00:00Z",
    decided_by_user_id: "u2",
    decided_by_name: "Olivia Park",
    ...overrides,
  };
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

describe("the kept badge", () => {
  it("asks first when stopping brings back a pause, and names its date", async () => {
    render(<KeptBadge keep={keep({ pause_returns_on: "2026-12-23T12:00:00Z" })} />, { wrapper });

    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));

    const dialog = await screen.findByRole("dialog", { name: "Stop keeping it?" });
    expect(dialog).toHaveTextContent("housekeeping pauses it on Dec 23, 2026");
    expect(apiClient.delete).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Stop keeping" }));
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1"));
  });

  it("stops nothing when the question is cancelled", async () => {
    render(<KeptBadge keep={keep({ pause_returns_on: "2026-12-23T12:00:00Z" })} />, { wrapper });

    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("says until when and by whom, and stops the keep without opening the row", async () => {
    const opened = vi.fn();
    render(
      <div role="button" tabIndex={0} onClick={opened} onKeyDown={opened}>
        <KeptBadge keep={keep()} />
      </div>,
      { wrapper },
    );

    expect(screen.getByText("Kept until Mar 10, 2027 by Olivia Park")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));

    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1"));
    expect(toast.success).toHaveBeenCalledWith("No longer kept");
    expect(opened).not.toHaveBeenCalled();
  });

  it("names the reader as you, and a keep with no end or no author plainly", () => {
    const { rerender } = render(<KeptBadge keep={keep({ decided_by_user_id: "me" })} />, {
      wrapper,
    });
    expect(screen.getByText("Kept until Mar 10, 2027 by you")).toBeVisible();

    rerender(
      <KeptBadge
        keep={keep({ expires_at: null, decided_by_user_id: null, decided_by_name: null })}
      />,
    );
    expect(screen.getByText("Kept")).toBeVisible();
  });

  it("says why a stop failed", async () => {
    vi.mocked(apiClient.delete).mockRejectedValue(new Error("boom"));
    render(<KeptBadge keep={keep()} />, { wrapper });

    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});
