import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PersonCardTrigger } from "./person-card-trigger";
import { Perm } from "@/types/permissions";
import { useOrgStore } from "@/stores";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: http,
}));

const granted = vi.hoisted(() => ({ permissions: new Set<string>() }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: string) => granted.permissions.has(permission) }),
}));

function draw(onRowClick = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      {/* A table row that opens its record when clicked, as data tables do. */}
      <div role="button" tabIndex={0} onClick={onRowClick} onKeyDown={onRowClick}>
        <PersonCardTrigger userId="anna" name="Anna Nowak">
          <span data-testid="face">AN</span>
        </PersonCardTrigger>
      </div>
    </QueryClientProvider>,
  );
  return onRowClick;
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  granted.permissions = new Set([Perm.membersView]);
  http.get.mockImplementation(async (path: string) =>
    path === "/presence"
      ? { items: [{ user_id: "anna", state: "available" }] }
      : {
          user_id: "anna",
          name: "Anna Nowak",
          has_avatar: false,
          avatar_color: null,
          role: "member",
          job_title: null,
          time_zone: null,
          shared_projects: [],
          shared_projects_total: 0,
        },
  );
});

describe("PersonCardTrigger", () => {
  it("opens the person's card from their face, reading it only then", async () => {
    draw();
    const face = screen.getByRole("button", { name: "Show Anna Nowak's card" });
    expect(http.get).not.toHaveBeenCalledWith("/people/anna");

    await userEvent.click(face);

    expect(await screen.findByRole("heading", { name: "Anna Nowak" })).toBeInTheDocument();
    expect(http.get).toHaveBeenCalledWith("/people/anna");
  });

  it("does not also act on the row the face sits in", async () => {
    const onRowClick = draw();

    await userEvent.click(screen.getByRole("button", { name: "Show Anna Nowak's card" }));

    expect(onRowClick).not.toHaveBeenCalled();
  });

  it("leaves the face as it was for a member who may not see the directory", () => {
    granted.permissions = new Set();
    draw();

    expect(screen.getByTestId("face")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /card/ })).not.toBeInTheDocument();
  });
});
