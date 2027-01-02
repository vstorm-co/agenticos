import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Mentionable } from "@/types/mention";
import { ChatInput } from "./chat-input";
import { messageOf } from "./composer-editor";
import { MainChatContext } from "./main-chat-context";

const DRIVE: Mentionable = { kind: "mcp", id: "gdrive", name: "Google Drive", detail: "gdrive_*" };
const REVIEWER: Mentionable = { kind: "agent", id: "a-review", name: "Reviewer", slug: "reviewer" };
const SEARCH: Mentionable = {
  kind: "capability",
  id: "web_research",
  name: "Web research",
  icon: "web_search",
};
const CONTRACTS: Mentionable = { kind: "collection", id: "kb-1", name: "Contracts" };

const offered = vi.fn(() => ({
  items: [DRIVE, SEARCH, REVIEWER, CONTRACTS],
  isLoading: false,
  isError: false,
}));
// Presence reads the server through the query layer, which this test does not mount;
// what each dot shows is covered in `components/presence/presence.test.tsx`.
vi.mock("@/components/presence/presence", () => ({
  Presence: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/hooks/use-presence", async (original) => ({
  ...(await original<typeof import("@/hooks/use-presence")>()),
  usePeoplePresence: () => new Map(),
}));
vi.mock("@/hooks/use-mentionables", () => ({
  useMentionables: (agentId: string | null) =>
    agentId === null ? { items: [], isLoading: false, isError: false } : offered(),
}));
const services = vi.hoisted(() => ({
  servers: [] as unknown[],
  connections: [] as unknown[],
  connect: vi.fn(),
}));
vi.mock("@/hooks/use-mcp-servers", () => ({
  useMcpCatalog: () => ({ servers: services.servers }),
}));
vi.mock("@/hooks/use-mcp-connections", () => ({
  useMcpConnections: () => ({ connections: services.connections, isLoading: false }),
}));
vi.mock("@/components/agents/connect-server-dialog", () => ({
  useConnectEntry:
    (_scope: string, { openForm }: { openForm: (entry: unknown) => void }) =>
    (entry: { auth: string }) =>
      entry.auth === "oauth" ? services.connect(entry) : openForm(entry),
  ConnectOwnServerDialog: ({ entry }: { entry: { name: string } | null }) =>
    entry && <p>Connect form for {entry.name}</p>,
}));
const phone = vi.hoisted(() => vi.fn(() => false));
vi.mock("@/hooks/use-phone-layout", async (original) => ({
  ...(await original<typeof import("@/hooks/use-phone-layout")>()),
  usePhoneLayout: phone,
}));
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => <span /> }));

function composer(props: Partial<React.ComponentProps<typeof ChatInput>> = {}) {
  const onSend = vi.fn();
  const view = render(<ChatInput onSend={onSend} agentId="a-chat" {...props} />);
  const box = screen.getByRole("textbox");
  /** What the message names as chips. */
  const marked = () =>
    [...box.querySelectorAll<HTMLElement>('[data-chip="mention"]')].map(
      (chip) => chip.dataset.text,
    );
  return { onSend, box, view, marked };
}

/** Replace what the box holds, the caret at its end - an edit the keyboard would take longer to make. */
function setText(box: HTMLElement, text: string) {
  box.textContent = text;
  const range = document.createRange();
  range.selectNodeContents(box);
  range.collapse(false);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.input(box);
}

beforeEach(() => {
  vi.clearAllMocks();
  phone.mockReturnValue(false);
  offered.mockReturnValue({
    items: [DRIVE, SEARCH, REVIEWER, CONTRACTS],
    isLoading: false,
    isError: false,
  });
});

describe("@-mentions in the composer", () => {
  it("offers what matches as the person types, and makes the pick a chip in the text", async () => {
    const { box, onSend, marked } = composer();
    await userEvent.type(box, "find the brief in @goo");

    const menu = screen.getByRole("listbox", { name: "Point the agent at" });
    expect(menu).toHaveTextContent("MCP servers");
    const [only, ...others] = screen.getAllByRole("option");
    expect(others).toEqual([]);
    // A server's tool prefix is an identifier, not something to read.
    expect(only).toHaveTextContent("Google Drive");
    expect(only).not.toHaveTextContent("gdrive_*");

    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(messageOf(box)).toBe("find the brief in @Google Drive ");
    expect(marked()).toEqual(["@Google Drive"]);
    // A chip is one thing: the caret steps over it and nobody edits half a name.
    const chip = box.querySelector('[data-chip="mention"]')!;
    expect(chip).toHaveAttribute("contenteditable", "false");
    expect(chip).toHaveTextContent("Google Drive");

    await userEvent.type(box, "now{Enter}");
    expect(onSend).toHaveBeenCalledWith(
      "find the brief in @Google Drive now",
      undefined,
      undefined,
      [DRIVE],
    );
    expect(marked()).toEqual([]);
    expect(messageOf(box)).toBe("");
  });

  it("offers other agents to bring in, each once, and sends the one named", async () => {
    const finance: Mentionable = {
      kind: "participant",
      id: "a-review",
      name: "Reviewer",
      slug: "reviewer",
    };
    const legal: Mentionable = { kind: "participant", id: "a-legal", name: "Legal", slug: "legal" };
    const { box, onSend } = composer({ participants: [finance, legal] });
    await userEvent.type(box, "@");

    // The agent the chat's agent delegates to is offered as somebody to answer,
    // not twice.
    expect(screen.getByRole("listbox")).toHaveTextContent("Bring into this chat");
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Reviewer",
      "Legal",
      "Google Drive",
      "Contracts",
      "Web research",
    ]);

    await userEvent.keyboard("{ArrowDown}{Enter}");
    await userEvent.type(box, "check clause 4{Enter}");
    expect(onSend).toHaveBeenCalledWith("@Legal check clause 4", undefined, undefined, [legal]);
  });

  it("moves through the menu with the arrows and Tab, and closes on Escape", async () => {
    const { box, marked } = composer();
    await userEvent.type(box, "@");
    expect(screen.getAllByRole("option")).toHaveLength(4);

    // Agents, servers, knowledge, then capabilities: the third row is Contracts.
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowUp}");
    expect(screen.getAllByRole("option")[2]).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Tab}");
    expect(marked()).toEqual(["@Contracts"]);

    await userEvent.type(box, "@");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(messageOf(box)).toBe("@Contracts @");
  });

  it("stops at the ten the server takes, and says so", async () => {
    const many: Mentionable[] = Array.from({ length: 11 }, (_, n) => ({
      kind: "collection",
      id: `kb-${n}`,
      name: `Book${n}`,
    }));
    offered.mockReturnValue({ items: many, isLoading: false, isError: false });
    const { box, marked } = composer();
    for (let n = 0; n < 10; n += 1) {
      await userEvent.type(box, `@Book${n}`);
      await userEvent.click(screen.getByRole("option", { name: new RegExp(`^Book${n}$`) }));
    }
    expect(marked()).toHaveLength(10);

    await userEvent.type(box, "@Book10");
    expect(screen.getByText("You can point at 10 things at most in one message.")).toBeVisible();
    expect(screen.queryByRole("option")).toBeNull();
  });

  it("keeps offering what is already picked, and a deleted chip is unpicked", async () => {
    const { box, onSend, marked } = composer();
    await userEvent.type(box, "@con");
    await userEvent.click(screen.getByRole("option", { name: /Contracts/ }));
    await userEvent.type(box, "and @con");
    await userEvent.click(screen.getByRole("option", { name: /Contracts/ }));
    expect(marked()).toEqual(["@Contracts", "@Contracts"]);
    await userEvent.type(box, "{Enter}");
    // Named twice, sent once.
    expect(onSend).toHaveBeenLastCalledWith("@Contracts and @Contracts", undefined, undefined, [
      CONTRACTS,
    ]);

    setText(box, "@Contrac ");
    expect(marked()).toEqual([]);
    await userEvent.type(box, "{Enter}");
    expect(onSend).toHaveBeenLastCalledWith("@Contrac", undefined, undefined, undefined);
  });

  it("tells the agent who to hand the work to, without changing who answers", async () => {
    const { box, onSend, marked } = composer();
    await userEvent.type(box, "@rev");
    await userEvent.keyboard("{Enter}");
    expect(marked()).toEqual(["@Reviewer"]);
    await userEvent.type(box, "check it{Enter}");
    expect(onSend).toHaveBeenCalledWith("@Reviewer check it", undefined, undefined, [REVIEWER]);
  });

  it("offers a capability by the name people know it by, however it is typed", async () => {
    const { box, marked } = composer();
    await userEvent.type(box, "@webresea");
    expect(screen.getByRole("listbox")).toHaveTextContent("Capabilities");
    await userEvent.keyboard("{Enter}");
    expect(marked()).toEqual(["@Web research"]);
  });

  it("drops what was picked for one agent when the thread switches to another", async () => {
    const { box, view, marked } = composer();
    await userEvent.type(box, "@goo{Enter}");
    expect(marked()).toEqual(["@Google Drive"]);

    view.rerender(<ChatInput onSend={vi.fn()} agentId="a-other" />);
    expect(marked()).toEqual([]);
    // The words stay; only the chip is gone, since the other agent cannot reach it.
    expect(messageOf(box)).toBe("@Google Drive ");
  });

  it("is not an email address, and offers nothing where the composer has no agent", async () => {
    const { box, view } = composer();
    await userEvent.type(box, "mail ann@exa");
    expect(screen.queryByRole("listbox")).toBeNull();

    view.unmount();
    const quiet = composer({ agentId: null });
    await userEvent.type(quiet.box, "@goo");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("keeps a partial room mention in the composer until suggestions arrive", () => {
    const { box, marked, onSend, view } = composer({
      agentId: null,
      roomMentions: true,
      loadingPeople: true,
    });
    setText(box, "@Mar");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(box).toHaveTextContent("@Mar");
    expect(screen.getByRole("listbox", { name: "Mention someone" })).toHaveTextContent("Loading");
    view.rerender(
      <ChatInput
        onSend={onSend}
        agentId={null}
        roomMentions
        people={[{ kind: "member", id: "m", name: "Maria Nowak", detail: null }]}
      />,
    );
    fireEvent.keyDown(box, { key: "Enter" });
    expect(marked()).toEqual(["@Maria Nowak"]);
    expect(onSend).not.toHaveBeenCalled();
  });

  it("allows literal text after dismissing a loading mention menu", () => {
    const { box, onSend } = composer({ roomMentions: true, loadingPeople: true });
    setText(box, "@Mar");
    fireEvent.keyDown(box, { key: "Escape" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledOnce();
    expect(onSend.mock.calls[0]?.[0]).toBe("@Mar");
  });

  it("says it is loading, says when the list failed, and picks with the mouse", async () => {
    offered.mockReturnValue({ items: [], isLoading: true, isError: false });
    const { box, marked } = composer();
    setText(box, "@");
    expect(screen.getByRole("listbox")).toHaveTextContent("Loading what this agent can use");

    offered.mockReturnValue({ items: [], isLoading: false, isError: true });
    setText(box, "@d");
    expect(screen.getByRole("listbox")).toHaveTextContent(
      "Could not load what this agent can use.",
    );

    offered.mockReturnValue({ items: [DRIVE], isLoading: false, isError: false });
    setText(box, "@dr");
    fireEvent.mouseEnter(screen.getByRole("option", { name: /Google Drive/ }));
    fireEvent.mouseDown(screen.getByRole("option", { name: /Google Drive/ }));
    expect(marked()).toEqual(["@Google Drive"]);
  });
});

describe("a project from @", () => {
  const LAUNCH: Mentionable = { kind: "project", id: "p-1", name: "Launch", detail: "Q4" };

  it("starts the chat in it rather than writing it into the message", async () => {
    const onPickProject = vi.fn();
    const { box, onSend, marked } = composer({ projects: [LAUNCH], onPickProject });
    await userEvent.type(box, "plan @laun");

    expect(screen.getByRole("listbox")).toHaveTextContent("Projects");
    await userEvent.keyboard("{Enter}");

    expect(onPickProject).toHaveBeenCalledWith("p-1");
    expect(messageOf(box)).toBe("plan ");
    expect(marked()).toEqual([]);

    await userEvent.type(box, "it{Enter}");
    expect(onSend).toHaveBeenCalledWith("plan it", undefined, undefined, undefined);
  });

  it("is not offered where the chat cannot choose a project", async () => {
    const { box } = composer();
    await userEvent.type(box, "@laun");
    expect(screen.queryByRole("option")).toBeNull();
  });
});

describe("a person from @", () => {
  const TOM: Mentionable = { kind: "member", id: "u-tom", name: "Tom Teammate", detail: "tom@x" };

  it("is offered as a person and asked about before the message goes out", async () => {
    let answer: (sent: Mentionable[] | null) => void = () => undefined;
    const confirmMentions = vi.fn(
      () => new Promise<Mentionable[] | null>((resolve) => (answer = resolve)),
    );
    const { box, onSend, marked } = composer({ people: [TOM], confirmMentions });
    await userEvent.type(box, "over to @tom");

    expect(screen.getByRole("listbox")).toHaveTextContent("People");
    await userEvent.keyboard("{Enter}");
    expect(marked()).toEqual(["@Tom Teammate"]);
    await userEvent.keyboard("{Enter}");

    expect(confirmMentions).toHaveBeenCalledWith([TOM]);
    expect(onSend).not.toHaveBeenCalled();
    expect(box).toHaveAttribute("contenteditable", "false");
    const form = box.closest("form");
    if (!form) throw new Error("Missing composer form");
    fireEvent.submit(form);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(
      fireEvent.paste(box, { clipboardData: { files: [], getData: () => "extra text" } }),
    ).toBe(false);
    fireEvent.input(box);
    expect(confirmMentions).toHaveBeenCalledTimes(1);
    answer([{ ...TOM, share: "view" }]);
    await vi.waitFor(() =>
      expect(onSend).toHaveBeenCalledWith("over to @Tom Teammate", undefined, undefined, [
        { ...TOM, share: "view" },
      ]),
    );
    expect(messageOf(box)).toBe("");
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(box).toHaveAttribute("contenteditable", "true");
  });

  // People are ordered by who is reachable, and a presence update can reorder them
  // while the menu is open: the highlight goes with the person (Codex on #3945).
  it("keeps the highlighted person when the list reorders under the menu", async () => {
    const KOWALSKA: Mentionable = { kind: "member", id: "u-k", name: "Ola Kowalska", detail: null };
    const NOWAK: Mentionable = { kind: "member", id: "u-n", name: "Ola Nowak", detail: null };
    const { box, view, marked } = composer({ people: [KOWALSKA, NOWAK] });
    await userEvent.type(box, "for @ola");
    await userEvent.keyboard("{ArrowDown}");

    view.rerender(<ChatInput onSend={vi.fn()} agentId="a-chat" people={[NOWAK, KOWALSKA]} />);
    expect(screen.getByRole("option", { selected: true })).toHaveTextContent("Ola Nowak");
    await userEvent.keyboard("{Enter}");

    expect(marked()).toEqual(["@Ola Nowak"]);
  });

  it("keeps the message in the box when the author goes back to it", async () => {
    const confirmMentions = vi
      .fn<(mentions: Mentionable[]) => Promise<Mentionable[] | null>>()
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce([TOM]);
    const { box, onSend } = composer({ people: [TOM], confirmMentions });
    await userEvent.type(box, "@tom");
    await userEvent.keyboard("{Enter}");
    await userEvent.type(box, "look{Enter}");

    await vi.waitFor(() => expect(confirmMentions).toHaveBeenCalled());
    expect(onSend).not.toHaveBeenCalled();
    expect(messageOf(box)).toBe("@Tom Teammate look");
    await vi.waitFor(() => expect(box).toHaveAttribute("contenteditable", "true"));
    fireEvent.keyDown(box, { key: "Enter" });
    await vi.waitFor(() => expect(onSend).toHaveBeenCalledTimes(1));
  });

  it("sends a message naming nobody without asking", async () => {
    const confirmMentions = vi.fn();
    const { box, onSend } = composer({ people: [TOM], confirmMentions });
    await userEvent.type(box, "@goo");
    await userEvent.keyboard("{Enter}");
    await userEvent.type(box, "go{Enter}");

    expect(confirmMentions).not.toHaveBeenCalled();
    expect(onSend).toHaveBeenCalledWith("@Google Drive go", undefined, undefined, [DRIVE]);
  });
});

describe("what the agent has, in the `+` menu", () => {
  const menu = async () => {
    const chat = render(
      <MainChatContext.Provider value>
        <ChatInput onSend={vi.fn()} agentId="a-chat" />
      </MainChatContext.Provider>,
    );
    const box = screen.getByRole("textbox");
    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    return { box, chat };
  };

  it("lists its connections beside the menu and puts the pick where the caret was", async () => {
    const { box } = await menu();
    // A kind the agent has nothing of has no row.
    expect(screen.queryByRole("button", { name: "Skills" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Connections" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search" }), "goo");
    await userEvent.click(screen.getByRole("button", { name: "Google Drive" }));

    expect(messageOf(box)).toBe("@Google Drive ");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("keeps what was typed, with a space before the name", async () => {
    const { box } = await menu();
    await userEvent.keyboard("{Escape}");
    box.focus();
    setText(box, "check");
    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    await userEvent.click(screen.getByRole("button", { name: "Knowledge" }));
    await userEvent.click(screen.getByRole("button", { name: "Contracts" }));

    expect(messageOf(box)).toBe("check @Contracts ");
  });

  it("says so when nothing matches", async () => {
    await menu();
    await userEvent.click(screen.getByRole("button", { name: "Connections" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search" }), "zzz");

    expect(screen.getByText("Nothing this agent can use matches.")).toBeInTheDocument();
  });

  it("offers the services the person has not connected, and connects one instead of naming it", async () => {
    const service = (key: string, name: string, auth: string) => ({ key, name, auth, url: null });
    services.servers = [
      service("gdrive", "Google Drive", "oauth"),
      service("notion", "Notion", "oauth"),
      service("linear", "Linear", "oauth"),
      service("stripe", "Stripe", "token"),
    ];
    services.connections = [{ catalog_key: "linear", is_enabled: true, authorized: true }];
    const { box } = await menu();
    await userEvent.click(screen.getByRole("button", { name: "Connections" }));

    expect(screen.getByText("Not connected")).toBeVisible();
    // The agent's own, and one the person already holds, are not offered again.
    expect(screen.getAllByRole("button", { name: /Google Drive/ })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: /Linear/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Notion/ }));
    expect(services.connect).toHaveBeenCalledWith(expect.objectContaining({ key: "notion" }));

    await userEvent.click(screen.getByRole("button", { name: /Stripe/ }));
    expect(screen.getByText("Connect form for Stripe")).toBeVisible();
    expect(messageOf(box)).toBe("");
  });

  const SCOUT: Mentionable = { kind: "participant", id: "a-scout", name: "Scout", slug: "scout" };
  const room = (roomAgent: { id: string; answers: boolean }, onSend = vi.fn()) => {
    render(
      <MainChatContext.Provider value>
        <ChatInput onSend={onSend} roomMentions roomAgent={roomAgent} participants={[SCOUT]} />
      </MainChatContext.Provider>,
    );
    return { box: screen.getByRole("textbox"), onSend };
  };
  const pickContracts = async () => {
    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    await userEvent.click(screen.getByRole("button", { name: "Knowledge" }));
    await userEvent.click(screen.getByRole("button", { name: "Contracts" }));
  };

  it("names a room's agent with the first thing of its that is picked", async () => {
    const { box, onSend } = room({ id: "a-scout", answers: false });
    await pickContracts();
    expect(messageOf(box)).toBe("@Scout @Contracts ");

    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(onSend.mock.calls[0]?.[3]).toEqual([SCOUT, CONTRACTS]);
  });

  it("asks nobody for an agent's things once the agent is taken out of the message", async () => {
    const { box, onSend } = room({ id: "a-scout", answers: false });
    await pickContracts();
    setText(box, "see @Contracts ");
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(onSend.mock.calls[0]?.[3]).toBeUndefined();
  });

  it("names no agent in the thread of one, which answers there", async () => {
    const { box } = room({ id: "a-scout", answers: true });
    await pickContracts();
    expect(messageOf(box)).toBe("@Contracts ");
  });

  it("offers nothing of an agent the person cannot ask", async () => {
    room({ id: "a-hidden", answers: false });
    await userEvent.click(screen.getByRole("button", { name: "Add to message" }));
    expect(screen.queryByRole("button", { name: "Knowledge" })).toBeNull();
  });

  it("opens the list inside a phone's sheet, with a way back", async () => {
    phone.mockReturnValue(true);
    const { box } = await menu();
    await userEvent.click(screen.getByRole("button", { name: "Connections" }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await userEvent.click(screen.getByRole("button", { name: "Knowledge" }));
    await userEvent.click(screen.getByRole("button", { name: "Contracts" }));

    expect(messageOf(box)).toBe("@Contracts ");
  });
});
