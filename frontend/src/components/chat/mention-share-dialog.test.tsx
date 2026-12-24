import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePeopleMentions, type MentionAccess } from "@/hooks/use-people-mentions";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore, useConversationStore, useOrgStore } from "@/stores";
import type { OrganizationMember, User } from "@/types";
import type { Mentionable } from "@/types/mention";
import { MentionShareDialog } from "./mention-share-dialog";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

function member(userId: string, fullName: string | null, email: string): OrganizationMember {
  return {
    id: `m-${userId}`,
    organization_id: "org-1",
    user_id: userId,
    role: "member",
    is_app_admin: false,
    email,
    full_name: fullName,
    avatar_url: null,
    avatar_color: 3,
    joined_at: "2026-12-01T00:00:00Z",
    source: "manual",
  };
}

const TOM: Mentionable = { kind: "member", id: "u-tom", name: "Tom" };
const RITA: Mentionable = { kind: "member", id: "u-rita", name: "Rita" };
const DRIVE: Mentionable = { kind: "mcp", id: "gdrive", name: "Google Drive" };

let access: MentionAccess[] = [];

/** The chat's side of it: the people offered, and what one send came to. */
function Harness({
  conversationId,
  mentions,
}: {
  conversationId: string | null;
  mentions: Mentionable[];
}) {
  const people = usePeopleMentions(conversationId, true);
  const [sent, setSent] = useState<string>("");
  return (
    <>
      <ul aria-label="offered">
        {people.items.map((item) => (
          <li key={item.id}>{`${item.name}|${item.detail ?? ""}`}</li>
        ))}
      </ul>
      <button
        onClick={() =>
          void people.confirm(mentions).then((result) => setSent(JSON.stringify(result)))
        }
      >
        send
      </button>
      <output>{sent}</output>
      <MentionShareDialog people={people.question} onAnswer={people.answer} />
    </>
  );
}

function renderHarness(conversationId: string | null, mentions: Mentionable[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Harness conversationId={conversationId} mentions={mentions} />
    </QueryClientProvider>,
  );
}

async function sent() {
  await waitFor(() => expect(screen.getByRole("status")).not.toBeEmptyDOMElement());
  return JSON.parse(screen.getByRole("status").textContent ?? "null") as Mentionable[] | null;
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ user: { id: "u-me" } as User });
  useConversationStore.setState({ pendingProjectId: null });
  access = [];
  vi.mocked(apiClient.get).mockImplementation(async (path) =>
    path === "/me/permissions"
      ? { permissions: [{ permission: "members:view", scope: "all" }] }
      : path === "/presence"
        ? { items: [] }
        : {
            items: [
              member("u-me", "Me", "me@x"),
              member("u-tom", "Tom", "tom@x"),
              member("u-rita", null, "rita@x"),
            ],
            total: 3,
          },
  );
  vi.mocked(apiClient.post).mockImplementation(async () => ({ items: access }));
});

afterEach(() => {
  useAuthStore.setState({ user: null });
});

describe("people from @", () => {
  it("offers every member but the author, by name with the address beside it", async () => {
    renderHarness("c-1", []);
    const offered = screen.getByRole("list", { name: "offered" });
    await waitFor(() =>
      expect(
        within(offered)
          .getAllByRole("listitem")
          .map((li) => li.textContent),
      ).toEqual(["Tom|tom@x", "rita@x|"]),
    );
  });

  it("offers the people who are available first", async () => {
    const members = vi.mocked(apiClient.get).getMockImplementation();
    vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
      path === "/presence"
        ? {
            items: [
              { user_id: "u-tom", state: "away", until: "2026-12-21T09:00:00Z", text: null },
              { user_id: "u-rita", state: "available" },
            ],
          }
        : members?.(path, options),
    );
    renderHarness("c-1", []);
    const offered = screen.getByRole("list", { name: "offered" });

    await waitFor(() =>
      expect(
        within(offered)
          .getAllByRole("listitem")
          .map((li) => li.textContent),
      ).toEqual(["rita@x|", "Tom|tom@x"]),
    );
    expect(apiClient.get).toHaveBeenCalledWith("/presence", {
      params: [
        ["user_ids", "u-tom"],
        ["user_ids", "u-rita"],
      ],
    });
  });

  it("sends without asking when everybody named can open the chat", async () => {
    access = [{ user_id: "u-tom", can_open: true, can_share: false }];
    renderHarness("c-1", [TOM, DRIVE]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));

    expect(await sent()).toEqual([TOM, DRIVE]);
    expect(apiClient.post).toHaveBeenCalledWith("/conversations/mention-access", {
      conversation_id: "c-1",
      project_id: null,
      user_ids: ["u-tom"],
    });
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("asks a new chat's question about the project it starts in", async () => {
    useConversationStore.setState({ pendingProjectId: "p-1" });
    access = [{ user_id: "u-tom", can_open: true, can_share: false }];
    renderHarness(null, [TOM]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));

    await sent();
    expect(apiClient.post).toHaveBeenCalledWith("/conversations/mention-access", {
      conversation_id: null,
      project_id: "p-1",
      user_ids: ["u-tom"],
    });
  });

  it("shares with whoever cannot open it, at the level the author picks", async () => {
    access = [
      { user_id: "u-tom", can_open: false, can_share: true },
      { user_id: "u-rita", can_open: true, can_share: false },
    ];
    renderHarness("c-1", [TOM, RITA]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("1 person can't open this chat");
    expect(within(dialog).getByRole("list")).toHaveTextContent("Tom");
    expect(within(dialog).getByRole("list")).not.toHaveTextContent("Rita");
    expect(within(dialog).getByRole("radiogroup", { name: "Share as" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("radio", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Share and send" }));

    expect(await sent()).toEqual([{ ...TOM, share: "edit" }, RITA]);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("offers no share where the author may not make one, and sends as written", async () => {
    access = [{ user_id: "u-tom", can_open: false, can_share: false }];
    renderHarness("c-1", [TOM]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Only the chat's owner can share it");
    expect(within(dialog).getByText("Can't be shared with")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Share and send" })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Send without sharing" }));

    expect(await sent()).toEqual([TOM]);
  });

  it("keeps the message when the author goes back to it", async () => {
    access = [{ user_id: "u-tom", can_open: false, can_share: true }];
    renderHarness("c-1", [TOM]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep editing" }));

    expect(await sent()).toBeNull();
  });

  it("keeps the message and says why when the question cannot be asked", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(404, "Conversation not found"));
    renderHarness("c-1", [TOM]);
    await userEvent.click(screen.getByRole("button", { name: "send" }));

    expect(await sent()).toBeNull();
    expect(toast.error).toHaveBeenCalledWith("Conversation not found");
  });
});
