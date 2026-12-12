import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { Presence } from "./presence";
import { useOrgStore } from "@/stores";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

/** Noon on the day of the tests, in the machine's own time zone. */
const NOW = new Date(2026, 11, 9, 12, 0);

function answer(presence: Record<string, unknown>) {
  http.get.mockResolvedValue({ items: [{ user_id: "anna", ...presence }] });
}

function draw(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}

function face() {
  return <span data-testid="face">AN</span>;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  useOrgStore.setState({ activeOrgId: "org-1" });
});

afterEach(() => {
  vi.useRealTimers();
});

/** The wrapper round the face, once the person's presence has arrived. */
async function settled(state: string): Promise<HTMLElement> {
  await waitFor(() =>
    expect(document.querySelector(`[data-presence="${state}"]`)).toBeInTheDocument(),
  );
  return document.querySelector(`[data-presence="${state}"]`) as HTMLElement;
}

const dot = (wrapper: HTMLElement) => wrapper.querySelector("[data-presence-dot]");

describe("Presence for a person", () => {
  it("draws a green dot for somebody available", async () => {
    answer({ state: "available" });
    draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    const wrapper = await settled("available");
    expect(screen.getByTestId("face")).toBeInTheDocument();
    expect(dot(wrapper)).toHaveClass("bg-success");
    expect(screen.getByText("Available")).toHaveClass("sr-only");
  });

  it("draws a dark dot and the time it ends for somebody in focus", async () => {
    answer({ state: "focus", until: new Date(2026, 11, 9, 14, 0).toISOString(), text: null });
    draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    const wrapper = await settled("focus");
    expect(dot(wrapper)).toHaveClass("bg-foreground");
    expect(screen.getByText(/^Focus until 2:00\sPM$/)).toBeInTheDocument();
  });

  it("draws a red dot and the time it ends for somebody in a meeting", async () => {
    answer({ state: "meeting", until: new Date(2026, 11, 9, 11, 30).toISOString(), text: null });
    draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    const wrapper = await settled("meeting");
    expect(dot(wrapper)).toHaveClass("bg-destructive");
    expect(screen.getByText(/^In a meeting until 11:30\sAM$/)).toBeInTheDocument();
  });

  it("draws a hollow ring, the return date and their line for somebody away", async () => {
    answer({ state: "away", until: new Date(2026, 11, 21, 9, 0).toISOString(), text: "Skiing" });
    draw(
      <Presence kind="person" userId="anna" surface="popover">
        {face()}
      </Presence>,
    );

    const wrapper = await settled("away");
    expect(dot(wrapper)).toHaveClass("border-muted-foreground", "bg-popover", "ring-popover");
    expect(screen.getByText(/^Away until Dec 21.* · Skiing$/)).toBeInTheDocument();
  });

  it("draws no dot for somebody offline, and still says so", async () => {
    answer({ state: "offline" });
    draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    const wrapper = await settled("offline");
    expect(dot(wrapper)).toBeNull();
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("draws only the face until the answer arrives", () => {
    http.get.mockReturnValue(new Promise(() => {}));
    const { container } = draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    expect(screen.getByTestId("face")).toBeInTheDocument();
    expect(container.querySelector("[data-presence-dot]")).toBeNull();
    expect(container.querySelector("[data-presence]")).toHaveAttribute("data-presence", "unknown");
  });

  it("fits its ring to the surface under the face", async () => {
    answer({ state: "available" });
    draw(
      <Presence kind="person" userId="anna" surface="card">
        {face()}
      </Presence>,
    );

    expect(dot(await settled("available"))).toHaveClass("ring-card");
  });
});

describe("Presence with a card", () => {
  it("makes the face open the person's card, and still says whether they can be reached", async () => {
    answer({ state: "available" });
    draw(
      <Presence kind="person" userId="anna" card={{ name: "Anna Nowak" }}>
        {face()}
      </Presence>,
    );

    await settled("available");
    const button = screen.getByRole("button", { name: "Show Anna Nowak's card" });
    expect(button).toHaveAccessibleDescription("Available");
    expect(button).toContainElement(screen.getByTestId("face"));
  });

  it("leaves the face alone where it is not asked for, such as in a menu row", async () => {
    answer({ state: "available" });
    draw(
      <Presence kind="person" userId="anna">
        {face()}
      </Presence>,
    );

    await settled("available");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("Presence for an agent", () => {
  it("wears the agent's own dot and asks the server nothing", () => {
    draw(
      <Presence kind="agent" state="waiting" label="Needs you">
        {face()}
      </Presence>,
    );

    expect(document.querySelector('[data-presence="waiting"]')).toBeInTheDocument();
    expect(screen.getByText("Needs you")).toBeInTheDocument();
    expect(http.get).not.toHaveBeenCalled();
  });
});
