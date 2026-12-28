import { render as draw, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";

import { ChatRoomBar } from "./chat-room-bar";
import { useOrgStore } from "@/stores";
import type { ChatPerson } from "@/types";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

function person(id: string, name: string): ChatPerson {
  return { user_id: id, name, has_avatar: false, avatar_color: null };
}

const ME = person("me", "Kacper");

function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return draw(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  http.get.mockResolvedValue({
    items: [
      { user_id: "a", state: "focus", until: "2026-12-09T14:00:00Z", text: null },
      { user_id: "b", state: "available" },
    ],
  });
});

describe("ChatRoomBar", () => {
  it("shows each face's own presence rather than a dot that is always green", async () => {
    render(<ChatRoomBar present={[ME, person("a", "Anna"), person("b", "Ola")]} meId="me" />);

    await waitFor(() =>
      expect(document.querySelector('[data-presence="focus"]')).toBeInTheDocument(),
    );
    expect(document.querySelector('[data-presence="available"]')).toBeInTheDocument();
    expect(http.get).toHaveBeenCalledTimes(1);
  });

  it("draws nothing for a chat the reader has to themselves", () => {
    const { container } = render(<ChatRoomBar present={[ME]} meId="me" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("names the one other person here, offering their card and nothing else", () => {
    render(<ChatRoomBar present={[ME, person("a", "Anna")]} meId="me" />);
    expect(screen.getByText("Anna is here too")).toBeInTheDocument();
    expect(
      screen.getAllByRole("button").map((button) => button.getAttribute("aria-label")),
    ).toEqual(["Show Anna's card"]);
  });

  it("counts a crowd past its faces", () => {
    const crowd = ["Anna", "Ola", "Piotr", "Ewa", "Jan"].map((name) => person(name, name));
    render(<ChatRoomBar present={[ME, ...crowd]} meId="me" />);

    expect(screen.getByText("5 people are here with you")).toBeInTheDocument();
    expect(screen.getByText("+1")).toBeInTheDocument();
  });
});
