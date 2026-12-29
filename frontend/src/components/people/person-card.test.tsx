import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PersonCard } from "./person-card";
import type { PersonCard as Card } from "@/lib/people-api";
import { qk } from "@/lib/query-keys";
import { ApiError } from "@/lib/api-client";
import { useOrgStore } from "@/stores";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: http,
}));

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => ({ push }),
}));

const NOW = new Date("2026-12-09T12:00:00Z");

const ANNA: Card = {
  user_id: "anna",
  name: "Anna Nowak",
  has_avatar: false,
  avatar_color: null,
  role: "admin",
  job_title: "Head of sales",
  time_zone: "Asia/Tokyo",
  shared_projects: [
    { id: "p-1", name: "Launch" },
    { id: "p-2", name: "Pricing" },
  ],
  shared_projects_total: 2,
};

function answer(card: Card | Error, presence: Record<string, unknown> = { state: "available" }) {
  http.get.mockImplementation(async (path: string) => {
    if (path === "/me/permissions")
      return { permissions: [{ permission: "members:view", scope: "all" }] };
    if (path === "/orgs") return { items: [{ id: "org-1", rooms_enabled: true }] };
    if (path === "/presence") return { items: [{ user_id: "anna", ...presence }] };
    if (card instanceof Error) throw card;
    return card;
  });
}

function draw(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <PersonCard userId="anna" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  useOrgStore.setState({ activeOrgId: "org-1" });
});

afterEach(() => vi.useRealTimers());

describe("PersonCard", () => {
  it("names the person, their role, job title and the time where they are", async () => {
    answer(ANNA);
    draw();

    expect(await screen.findByRole("heading", { name: "Anna Nowak" })).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByText("Head of sales")).toBeInTheDocument();
    // Noon UTC is nine in the evening in Tokyo.
    expect(screen.getByText(/^9:00\sPM local time$/)).toBeInTheDocument();
  });

  it("uses the organization's name for a custom role", async () => {
    answer({ ...ANNA, role: "custom", custom_role_name: "UX lead" });
    draw();

    expect(await screen.findByText("UX lead")).toBeInTheDocument();
    expect(screen.queryByText("custom")).not.toBeInTheDocument();
  });

  it("says whether they can be reached, with the end and the line of a status", async () => {
    answer(ANNA, { state: "focus", until: "2026-12-09T14:00:00Z", text: "Writing" });
    draw();

    expect(await screen.findByText(/^Focus until .+ · Writing$/)).toBeInTheDocument();
  });

  it("puts the same dot on their face as everywhere else, and none when they are offline", async () => {
    answer(ANNA, { state: "focus", until: "2026-12-09T14:00:00Z", text: null });
    const { container, unmount } = draw();

    await screen.findByText(/^Focus until /);
    const dot = container.querySelector("[data-presence-dot]");
    expect(dot).toHaveClass("bg-foreground", "ring-popover");
    // The line under the name already says it in words, so the dot is not read twice.
    expect(dot).toHaveAttribute("aria-hidden");
    unmount();

    answer(ANNA, { state: "offline" });
    const offline = draw();
    await screen.findByText("Offline");
    expect(offline.container.querySelector("[data-presence-dot]")).toBeNull();
  });

  it("links the projects both people work in", async () => {
    answer(ANNA);
    draw();

    expect(await screen.findByRole("link", { name: "Launch" })).toHaveAttribute(
      "href",
      "/projects/p-1",
    );
    expect(screen.getByRole("link", { name: "Pricing" })).toHaveAttribute("href", "/projects/p-2");
    expect(screen.queryByText(/more/)).not.toBeInTheDocument();
  });

  it("counts the shared projects it does not list", async () => {
    answer({ ...ANNA, shared_projects_total: 7 });
    draw();

    expect(await screen.findByText("and 5 more")).toBeInTheDocument();
  });

  it("says when they share no project, and leaves out what they did not fill in", async () => {
    answer({
      ...ANNA,
      job_title: null,
      time_zone: null,
      shared_projects: [],
      shared_projects_total: 0,
    });
    draw();

    expect(await screen.findByText("No projects you both work in.")).toBeInTheDocument();
    expect(screen.queryByText(/local time/)).not.toBeInTheDocument();
    expect(screen.queryByText("Head of sales")).not.toBeInTheDocument();
  });

  it("opens the reader's own conversation with them", async () => {
    answer(ANNA);
    const read = http.get.getMockImplementation()!;
    http.get.mockImplementation(async (path: string) =>
      path === "/me/permissions"
        ? {
            permissions: [
              { permission: "members:view", scope: "all" },
              { permission: "rooms:create", scope: "all" },
            ],
          }
        : read(path),
    );
    http.post.mockResolvedValue({ id: "d-1" });
    draw();
    // A question waiting in this tab's queue would be lost: it asks first.
    useUnsavedChangesStore.getState().register("queue", { save: undefined, discard: vi.fn() });
    fireEvent.click(await screen.findByRole("button", { name: "Message" }));
    await waitFor(() => expect(useUnsavedChangesStore.getState().prompt).not.toBeNull());
    expect(push).not.toHaveBeenCalled();
    await useUnsavedChangesStore.getState().answer("discard");
    useUnsavedChangesStore.getState().unregister("queue");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/room?id=d-1"));
    expect(http.post).toHaveBeenCalledWith("/rooms/direct", { user_id: "anna" });
  });

  it("hides Message when the active organization disables Rooms", async () => {
    answer(ANNA);
    const read = http.get.getMockImplementation()!;
    http.get.mockImplementation(async (path: string) =>
      path === "/me/permissions"
        ? { permissions: [{ permission: "rooms:create", scope: "all" }] }
        : read(path),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    draw(client);
    expect(await screen.findByRole("button", { name: "Message" })).toBeVisible();

    act(() => {
      client.setQueryData(qk.organizations.list(), [{ id: "org-1", rooms_enabled: false }]);
    });

    await waitFor(() => expect(screen.queryByRole("button", { name: "Message" })).toBeNull());
    expect(screen.getByRole("heading", { name: "Anna Nowak" })).toBeVisible();
  });

  it("leaves out a time zone the browser does not know", async () => {
    answer({ ...ANNA, time_zone: "Mars/Olympus" });
    draw();

    await screen.findByRole("heading", { name: "Anna Nowak" });
    expect(screen.queryByText(/local time/)).not.toBeInTheDocument();
  });

  it("says the card could not be read, for a person who left or a failed request", async () => {
    answer(new ApiError(404, "Person not found"));
    draw();

    expect(await screen.findByText("Could not load this card.")).toBeInTheDocument();
  });
});
