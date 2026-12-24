import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReadersDialog, ReadFaces, readersByMessage } from "./read-by";
import { apiClient } from "@/lib/api-client";
import { useOrgStore } from "@/stores/org-store";
import { activity, ADA, GRACE } from "@/test-utils/room-activity";
import { ME, member, wrapper } from "@/test-utils/rooms";
import type { ChatMessage } from "@/types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

const says = (id: string, minute: number, by: string) =>
  ({
    id,
    role: "user",
    timestamp: new Date(`2026-12-14T09:0${minute}:00Z`),
    sender: { user_id: by },
  }) as ChatMessage;
const reader = (person: typeof GRACE, minute: number) => ({
  ...person,
  read_at: `2026-12-14T09:0${minute}:30Z`,
});

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: "o-1" });
  vi.mocked(apiClient.get).mockImplementation(async (url: string) =>
    url.endsWith("/activity")
      ? activity({ readers: [reader(GRACE, 3)] })
      : {
          items: [member(ME, "Ada"), member("u-grace", "Grace"), member("u-linus", "Linus")],
          total: 3,
        },
  );
});

describe("who has read a message", () => {
  it("puts each face under the last message its person saw, not under their own", () => {
    const messages = [says("m-1", 1, "u-ada"), says("m-2", 2, "u-ada"), says("m-3", 4, "u-grace")];
    const under = readersByMessage(messages, [reader(GRACE, 3), reader(ADA, 0)]);
    expect([...under.keys()]).toEqual(["m-2"]);
    expect(readersByMessage(messages, [reader(GRACE, 5)]).size).toBe(0);
  });

  it("names them, counts the rest, and opens the list", async () => {
    const onOpen = vi.fn();
    const many = Array.from({ length: 7 }, (_, index) => ({
      ...reader(GRACE, 3),
      user_id: `u-${index}`,
    }));
    render(<ReadFaces readers={many} onOpen={onOpen} />, { wrapper });
    const faces = screen.getByRole("button", { name: /^Read by Grace, Grace/ });
    expect(faces).toHaveTextContent("+2");
    await userEvent.click(faces);
    expect(onOpen).toHaveBeenCalled();
  });

  it("lists who read it and who has not, without its author and me", async () => {
    render(
      <ReadersDialog
        roomId="r-1"
        writtenAt={Date.parse("2026-12-14T09:02:00Z")}
        authorId={ME}
        myId={ME}
        onClose={vi.fn()}
      />,
      { wrapper },
    );
    expect(await screen.findByRole("region", { name: "Read by 1 person" })).toHaveTextContent(
      /Grace.*Last here/,
    );
    const waiting = await screen.findByRole("region", { name: "1 person has not read it yet" });
    expect(waiting).toHaveTextContent("Linus");
    expect(screen.queryByText("Ada")).toBeNull();
  });

  it("says nobody has yet to read it when the list of readers is cut short", async () => {
    const many = Array.from({ length: 200 }, (_, at) => ({
      ...reader(GRACE, 3),
      user_id: `u-${at}`,
    }));
    vi.mocked(apiClient.get).mockImplementation(async (url: string) =>
      url.endsWith("/activity")
        ? activity({ readers: many })
        : { items: [member("u-linus", "Linus")], total: 1 },
    );
    render(
      <ReadersDialog
        roomId="r-1"
        writtenAt={Date.parse("2026-12-14T09:02:00Z")}
        onClose={vi.fn()}
      />,
      { wrapper },
    );
    expect(await screen.findByRole("region", { name: "Read by 200 people" })).toBeVisible();
    expect(screen.queryByText("Linus")).toBeNull();
  });
});
