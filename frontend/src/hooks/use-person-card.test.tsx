import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { usePersonCard } from "./use-person-card";
import type { PersonCard } from "@/lib/people-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

const ANNA: PersonCard = {
  user_id: "anna",
  name: "Anna Nowak",
  has_avatar: false,
  avatar_color: null,
  role: "member",
  job_title: null,
  time_zone: null,
  shared_projects: [],
  shared_projects_total: 0,
};

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "me" });
  http.get.mockResolvedValue(ANNA);
});

describe("usePersonCard", () => {
  it("reads the card once it is opened, per organization and reader", async () => {
    const { result } = renderHook(() => usePersonCard("anna", true), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(ANNA));
    expect(http.get).toHaveBeenCalledWith("/people/anna");
    expect(client.getQueryData(qk.people.card("org-1", "anna", "me"))).toEqual(ANNA);
  });

  it("asks nothing while the card is closed", async () => {
    renderHook(() => usePersonCard("anna", false), { wrapper });

    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(http.get).not.toHaveBeenCalled();
  });

  it("asks nothing before an organization is chosen", async () => {
    useOrgStore.setState({ activeOrgId: null });
    renderHook(() => usePersonCard("anna", true), { wrapper });

    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(http.get).not.toHaveBeenCalled();
  });
});
