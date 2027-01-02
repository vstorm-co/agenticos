import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useComposerTools } from "./composer-tools";
import { MessageKeeps, MessageWords } from "./message-keeps";
import { RoomCatchUp } from "./room-catch-up";
import { RoomIntro } from "./room-intro";
import { RoomKeepsLine, RoomKeepsRows, RoomPanelButton } from "./room-keeps";
import { RoomKeepsPanel } from "./room-keeps-panel";
import { RoomSearchDialog } from "./room-search-dialog";
import { RoomWorkBar } from "./room-work-bar";
import { RoomTaskRow } from "./room-task-row";
import { useRoomMessageActions } from "./use-room-message-actions";
import { ChatWorkspaceProvider } from "@/components/chat/chat-workspace-context";
import { ChatWorkspaceFrame } from "@/components/chat/chat-workspace-frame";
import { ReactionChips } from "@/components/chat/reaction-chips";
import { RoomThreadsContext } from "@/components/chat/room-threads";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { activity, ADA, GRACE, mark, poll, task } from "@/test-utils/room-activity";
import { ME, member, room, wrapper } from "@/test-utils/rooms";
import type { ChatPerson } from "@/types";
import type { Agent } from "@/types/agents";
import type { Room } from "@/types/room";
import type { RoomActivity } from "@/types/room-activity";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const SCOUT = {
  id: "a-1",
  slug: "scout",
  name: "Scout",
  has_avatar: false,
  avatar_color: null,
  status: "published",
  can_run: true,
} as Agent;
const LOOKED_AT = { ...SCOUT, id: "a-2", name: "Not mine to run", can_run: false };
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [SCOUT, LOOKED_AT] }) }));
let agreed = true;
vi.mock("@/components/chat/ai-consent-gate", () => ({
  useAiConsentRequired: () => !agreed,
  AiConsentGate: () => <p>Agree first</p>,
}));

let mayCreateTables = true;
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => mayCreateTables }),
}));
const push = vi.fn();
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));

let now: RoomActivity;
let answers: Record<string, unknown>;

beforeEach(() => {
  vi.resetAllMocks();
  mayCreateTables = true;
  agreed = true;
  now = activity();
  answers = {
    "/rooms/r-launch/members": { items: [member(ME, "Ada"), member("u-grace", "Grace")], total: 2 },
  };
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ user: { id: ME } as never });
  vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) => {
    if (endpoint === "/rooms/r-launch/activity") return now;
    const known = Object.keys(answers).find((path) => endpoint.startsWith(path));
    if (known) return answers[known];
    throw new Error(`unexpected GET ${endpoint}`);
  });
  for (const change of [apiClient.post, apiClient.put, apiClient.delete])
    vi.mocked(change).mockImplementation(async () => now);
});

function Beside({ of }: { of: Room }) {
  return (
    <ChatWorkspaceProvider room shared conversationId={of.id}>
      <RoomPanelButton room={of} />
      <RoomKeepsLine room={of} />
      <RoomKeepsPanel room={of} />
      <ChatWorkspaceFrame panel="files">
        <RoomKeepsRows room={of} />
      </ChatWorkspaceFrame>
    </ChatWorkspaceProvider>
  );
}
/** Opens one of the things the room keeps from the list of them. */
const tab = async (name: string) => {
  const back = screen.queryByRole("button", { name: "Back" });
  if (back) await userEvent.click(back);
  // Once in the list of what it keeps, once among the panel's icons.
  await userEvent.click(screen.getAllByTitle(name)[0]!);
  return screen.getByRole("complementary", { name });
};
const beside = async (of = room()) => {
  render(<Beside of={of} />, { wrapper });
  await userEvent.click(screen.getByRole("button", { name: /^Tasks, decisions and files/ }));
  return tab("Tasks");
};

describe("what a room keeps (#3902)", () => {
  it("opens beside the messages with one button, which also closes it", async () => {
    expect(within(await beside()).getByText("No tasks yet")).toBeVisible();
    for (const [name, said] of [
      ["Decisions", "No decisions yet"],
      ["Pinned", "Nothing pinned"],
      ["To send", "Nothing waiting to be sent"],
    ] as const)
      expect(within(await tab(name)).getByText(said)).toBeVisible();
    const button = screen.getByRole("button", { name: "Tasks, decisions and files" });
    expect(button).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("starts a task and a decision from its panel, without a message", async () => {
    now = activity({ can_edit_tasks: true });
    const panel = await beside();
    await userEvent.click(await within(panel).findByRole("button", { name: "New task" }));
    const dialog = screen.getByRole("dialog", { name: "New task" });
    expect(within(dialog).getByRole("button", { name: "Make task" })).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "Call the printer");
    await userEvent.click(within(dialog).getByRole("button", { name: "Make task" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/tasks", {
        title: "Call the printer",
        assignee_user_id: ME,
      }),
    );
    now = activity({ decisions: [mark({ kind: "decision", text: "Ship Friday" })] });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(
      within(await tab("Decisions")).getByRole("button", { name: "New decision" }),
    );
    await userEvent.type(screen.getByRole("textbox", { name: "What was agreed" }), "Ship Friday");
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/decisions", {
        text: "Ship Friday",
      }),
    );
    // Once it holds something, the button moves to its header.
    await waitFor(() => expect(screen.queryByText("No decisions yet")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "New decision" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("only shows an archived room what it kept", async () => {
    now = activity({ can_edit_tasks: true });
    const panel = await beside(room({ is_archived: true }));
    expect(within(panel).getByText("No tasks yet")).toBeVisible();
    expect(within(panel).queryByRole("button", { name: "New task" })).toBeNull();
  });

  it("has a row for each thing it keeps, and each line leads back to its message", async () => {
    now = activity({
      pins: [mark()],
      decisions: [
        mark({
          kind: "decision",
          message_id: "m-2",
          text: "Ship Friday",
          author: null,
          agent_id: "a-1",
          marked_by: null,
        }),
      ],
      tasks: [task(), task({ task_id: "t-2", status: "done", title: "Old one" })],
      scheduled: [
        { id: "s-1", content: "Good morning", send_at: "2026-12-24T08:00:00Z", refusal: null },
        { id: "s-2", content: "Too late", send_at: "2026-12-24T08:00:00Z", refusal: "Archived" },
      ],
    });
    await beside();
    let panel = await tab("Pinned");
    expect(await within(panel).findByRole("link", { name: /The plan/ })).toHaveAttribute(
      "href",
      "/room?id=r-launch&message=m-1",
    );
    expect(within(panel).getByText(/Pinned by Grace/)).toBeVisible();
    await userEvent.click(within(panel).getByRole("button", { name: "Remove: The plan" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/rooms/r-launch/messages/m-1/marks/pin");

    panel = await tab("Decisions");
    expect(within(panel).getByRole("link", { name: /Ship Friday/ })).toHaveTextContent("Scout");

    panel = await tab("To send");
    expect(within(panel).getByText("Archived")).toBeVisible();
    vi.mocked(apiClient.delete).mockResolvedValueOnce([]);
    await userEvent.click(within(panel).getByRole("button", { name: "Remove: Good morning" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/rooms/r-launch/scheduled/s-1");
    expect(
      screen.getByRole("button", { name: /^Tasks.*: 1 task · 1 decision · 1 pinned/ }),
    ).toBeVisible();
  });

  it("stays beside the message it led to, and leaves the way when it covers it", async () => {
    now = activity({ pins: [mark()] });
    await beside();
    const panel = await tab("Pinned");
    const link = await within(panel).findByRole("link", { name: /The plan/ });
    const frame = panel.closest<HTMLElement>("[id*='-panel-']")!;
    const button = screen.getByRole("button", { name: /^Tasks, decisions and files/ });
    frame.style.position = "relative";
    await userEvent.click(link);
    expect(button).toHaveAttribute("aria-expanded", "true");
    frame.style.position = "absolute";
    await userEvent.click(link);
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("is a quiet line under a phone's room name, and nothing where the room is empty", async () => {
    now = activity({ tasks: [task()] });
    render(<Beside of={room()} />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "1 task" }));
    expect(screen.getByRole("complementary", { name: "Tasks" })).toBeVisible();
  });

  it("only shows an archived room's", async () => {
    now = activity({ pins: [mark()], tasks: [task()] });
    const panel = await beside(room({ is_archived: true }));
    expect(await within(panel).findByRole("link", { name: "Call the printer" })).toBeVisible();
    expect(within(panel).queryByRole("button", { name: "Open the task board" })).toBeNull();
    for (const status of within(panel).queryAllByRole("button", { name: /Change status/ }))
      expect(status).toBeDisabled();
    const pinned = await tab("Pinned");
    expect(within(pinned).getByRole("link", { name: /The plan/ })).toBeVisible();
    expect(within(pinned).queryByRole("button", { name: /Remove/ })).toBeNull();
  });
});

describe("a room's task board", () => {
  it("stacks its tasks by status, moved by dragging or from a menu", async () => {
    now = activity({
      tasks: [
        task(),
        task({ task_id: "t-2", status: "blocked", title: "Stuck", due_at: "2020-01-01T00:00:00Z" }),
      ],
    });
    const panel = await beside();
    const planned = within(panel).getByRole("region", { name: "To do" });
    const card = await within(planned).findByText("Call the printer");
    expect(
      within(within(panel).getByRole("region", { name: "Blocked" })).getByText("Stuck"),
    ).toBeVisible();
    // A status nobody is in stays out of the way; the everyday ones are always there.
    expect(within(panel).queryByRole("region", { name: "Cancelled" })).toBeNull();
    const done = within(panel).getByRole("region", { name: "Done" });

    fireEvent.dragOver(done);
    fireEvent.drop(done);
    expect(apiClient.put).not.toHaveBeenCalled();
    fireEvent.dragStart(card);
    fireEvent.dragOver(done);
    fireEvent.dragLeave(done);
    fireEvent.drop(done);
    fireEvent.dragEnd(card);
    await waitFor(() =>
      expect(apiClient.put).toHaveBeenCalledWith("/rooms/r-launch/tasks/t-1/status", {
        status: "done",
      }),
    );
    await userEvent.click(
      within(panel).getByRole("button", { name: "Stuck: Blocked. Change status" }),
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "In progress" }));
    expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/tasks/t-2/status", {
      status: "in_progress",
    });
  });

  it("opens as a table, and says a refusal", async () => {
    now = activity({ tasks: [task()] });
    const panel = await beside();
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(400, "Table limit reached"));
    await userEvent.click(within(panel).getByRole("button", { name: "Open the task board" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(push).not.toHaveBeenCalled();

    vi.mocked(apiClient.post).mockResolvedValueOnce({ table_id: "tb-1" });
    await userEvent.click(within(panel).getByRole("button", { name: "Open the task board" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/tables/tb-1"));
    expect(apiClient.post).toHaveBeenLastCalledWith("/tasks/boards", {
      scope: "room",
      scope_id: "r-launch",
    });
  });

  it("is not opened as a table by somebody who may not create one", async () => {
    mayCreateTables = false;
    now = activity({ tasks: [task()] });
    const panel = await beside();
    expect(within(panel).queryByRole("button", { name: "Open the task board" })).toBeNull();
  });

  it("offers no table before there is a task", async () => {
    const panel = await beside();
    expect(within(panel).queryByRole("button", { name: "Open the task board" })).toBeNull();
  });
});

describe("over a room's first message", () => {
  it("says which room this is and what it is for", () => {
    const { rerender } = render(<RoomIntro room={room({ description: "Ship on Friday" })} />, {
      wrapper,
    });
    expect(screen.getByText("Launch")).toBeVisible();
    expect(screen.getByText("Ship on Friday")).toBeVisible();
    rerender(<RoomIntro room={room()} />);
    expect(screen.getByText("This is where the room begins.")).toBeVisible();
    rerender(<RoomIntro room={room({ name: "Grace", direct: GRACE })} />);
    expect(screen.getByText("This is where your conversation with Grace begins.")).toBeVisible();
  });
});

describe("a reaction's faces", () => {
  const faces = (people: ChatPerson[]) =>
    render(
      <RoomThreadsContext.Provider
        value={{ replies: () => [], people: new Map(people.map((one) => [one.user_id, one])) }}
      >
        <ReactionChips
          groups={[{ emoji: "👍", count: 1, people: ["Grace"], mine: false }]}
          onToggle={null}
        />
      </RoomThreadsContext.Provider>,
      { wrapper },
    ).container;

  it("wear the person's own colour, unless two people share the name", () => {
    const colour = { ...GRACE, name: "Grace", avatar_color: 3 };
    const own = faces([colour]).innerHTML;
    const shared = faces([colour, { ...colour, user_id: "u-other" }]).innerHTML;
    expect(own).not.toBe(shared);
  });
});

describe("under a message", () => {
  const under = (content = "Let us talk about it") =>
    render(<MessageKeeps roomId="r-launch" messageId="m-1" content={content} />, { wrapper })
      .container;

  it("names a decision the message already spells out, without repeating it", async () => {
    now = activity({ decisions: [mark({ kind: "decision", text: "Ship Friday" })] });
    under("📞 4 min · Ada, Grace\n\nShip\nFriday");
    expect(await screen.findByText("Decision")).toBeVisible();
    expect(screen.queryByText("Ship Friday")).toBeNull();
  });

  it("takes no vote and moves no task in an archived room", async () => {
    now = activity({ polls: [poll()], tasks: [task()] });
    render(<MessageKeeps roomId="r-launch" messageId="m-1" content="" readOnly />, { wrapper });
    await screen.findByText(poll().question);
    for (const control of screen.queryAllByRole("button")) expect(control).toBeDisabled();
  });

  it("leaves a poll's question to its card, and keeps any other words", async () => {
    now = activity({ polls: [poll()] });
    const asked = [poll().question, "", ...poll().options.map((one) => `- ${one.text}`)].join("\n");
    const words = (content: string) => (
      <MessageWords roomId="r-launch" messageId="m-1" content={content}>
        <p>{content.slice(0, 9)}</p>
      </MessageWords>
    );
    const { rerender, container } = render(words(asked), { wrapper });
    await waitFor(() => expect(container).toBeEmptyDOMElement());
    rerender(words(`Two dates fit.\n\n${asked}`));
    expect(screen.getByText("Two dates")).toBeVisible();
  });

  it("leaves a call's line to its card", async () => {
    const held = { id: "c-1", message_id: "m-1", started_at: "2026-12-14T09:00:00Z" };
    now = activity({ calls: [{ ...held, minutes: 4, people: [GRACE], notes: "" }] });
    const { container } = render(
      <MessageWords roomId="r-launch" messageId="m-1" content="Voice call">
        <p>Voice call</p>
      </MessageWords>,
      { wrapper },
    );
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("draws nothing for a message nobody kept", async () => {
    now = activity({ pins: [mark({ message_id: "m-9" })] });
    const container = under();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the pin, the decision and the work, whose status changes there", async () => {
    now = activity({
      pins: [mark({ marked_by: null })],
      decisions: [mark({ kind: "decision", text: "Ship Friday" })],
      tasks: [
        task(),
        task({ task_id: "t-2", assignee: null, agent_id: "a-1", title: "Research" }),
        task({ task_id: "t-3", assignee: null, agent_id: "a-gone", title: "Hidden agent" }),
        task({ task_id: "t-4", assignee: null, title: "Nobody" }),
      ],
    });
    under();
    expect(await screen.findByText("Pinned")).toBeVisible();
    expect(screen.getByText("Ship Friday")).toBeVisible();
    expect(screen.getByText("With Scout")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Call the printer: To do. Change status" }),
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "Done" }));
    expect(apiClient.put).toHaveBeenCalledWith("/rooms/r-launch/tasks/t-1/status", {
      status: "done",
    });
  });

  it("votes, takes a vote back, and ends the poll", async () => {
    now = activity({ polls: [poll()] });
    under();
    await userEvent.click(await screen.findByRole("button", { name: /Sushi/ }));
    expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/polls/m-1/vote", {
      choices: [1],
    });
    await userEvent.click(screen.getByRole("button", { name: "End poll" }));
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/polls/m-1/close");
  });

  it("adds to and takes from several answers", async () => {
    now = activity({ polls: [poll({ multiple: true, my_choices: [0] })] });
    under();
    await userEvent.click(await screen.findByRole("button", { name: /Sushi/ }));
    expect(apiClient.put).toHaveBeenLastCalledWith(expect.anything(), { choices: [0, 1] });
    await userEvent.click(screen.getByRole("button", { name: /Pizza/, pressed: true }));
    expect(apiClient.put).toHaveBeenLastCalledWith(expect.anything(), { choices: [] });
  });

  it("only shows a closed poll", async () => {
    now = activity({ polls: [poll({ closed: true })] });
    under();
    expect(await screen.findByRole("button", { name: /Pizza/ })).toBeDisabled();
    expect(screen.getByText(/Closed/)).toBeVisible();
    // The share of those who voted, not of the leading answer.
    expect(screen.getByRole("button", { name: /Pizza/ })).toHaveTextContent(/\d+%/);
  });
});

function Menu({ roomId }: { roomId?: string }) {
  const { forMessage, dialogs } = useRoomMessageActions(roomId);
  const actions = forMessage?.({ id: "m-1", content: "Call the printer\nbefore noon" }) ?? [];
  return (
    <>
      {actions.map((action) => (
        <button key={action.id} onClick={action.onSelect}>
          {action.label}
        </button>
      ))}
      {dialogs}
    </>
  );
}

describe("a room message's own actions", () => {
  it("move no task for somebody who may not edit the room's board", async () => {
    now = activity({ can_edit_tasks: false, tasks: [task()] });
    render(<RoomTaskRow roomId="r-launch" task={task()} />, { wrapper });
    expect(await screen.findByRole("button", { name: /Change status/ })).toBeDisabled();
  });

  it("offer no task to somebody who may not edit the room's board", async () => {
    now = activity({ can_edit_tasks: false, pins: [mark()] });
    render(<Menu roomId="r-launch" />, { wrapper });
    expect(await screen.findByRole("button", { name: "Unpin" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Make a task" })).toBeNull();
  });

  it("answer into the room they were asked in, though the reader opened another", async () => {
    let answer = (_: unknown) => {};
    vi.mocked(apiClient.put).mockImplementationOnce(() => new Promise((done) => (answer = done)));
    const { rerender } = render(<Menu roomId="r-launch" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Pin in the room" }));
    rerender(<Menu roomId="r-other" />);
    await act(async () => answer(activity({ pins: [mark()] })));
    expect(screen.getByRole("button", { name: "Pin in the room" })).toBeVisible();
    rerender(<Menu roomId="r-launch" />);
    expect(await screen.findByRole("button", { name: "Unpin" })).toBeVisible();
  });

  it("are absent outside a room", () => {
    render(<Menu />, { wrapper });
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("pin a message, and keep it as a decision in the reader's words", async () => {
    render(<Menu roomId="r-launch" />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Pin in the room" }));
    expect(apiClient.put).toHaveBeenCalledWith("/rooms/r-launch/messages/m-1/marks/pin", {
      text: undefined,
    });
    await userEvent.click(screen.getByRole("button", { name: "Keep as a decision" }));
    const words = screen.getByRole("textbox", { name: "What was agreed" });
    expect(words).toHaveValue("Call the printer before noon");
    await userEvent.clear(words);
    expect(screen.getByRole("button", { name: "Keep" })).toBeDisabled();
    await userEvent.type(words, "Printer it is");
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/messages/m-1/marks/decision", {
      text: "Printer it is",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("take both back", async () => {
    now = activity({ pins: [mark()], decisions: [mark({ kind: "decision" })] });
    render(<Menu roomId="r-launch" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Unpin" }));
    await userEvent.click(screen.getByRole("button", { name: "Not a decision any more" }));
    expect(vi.mocked(apiClient.delete).mock.calls.map(([path]) => path)).toEqual([
      "/rooms/r-launch/messages/m-1/marks/pin",
      "/rooms/r-launch/messages/m-1/marks/decision",
    ]);
  });

  it("hand it to a person or to an agent, and say a refusal", async () => {
    render(<Menu roomId="r-launch" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Make a task" }));
    expect(screen.getByRole("textbox", { name: "What to do" })).toHaveValue("Call the printer");
    await userEvent.type(screen.getByRole("textbox", { name: "What to do" }), " now");
    await userEvent.click(screen.getByRole("combobox", { name: "Who does it" }));
    await userEvent.click(await screen.findByRole("option", { name: "Grace" }));
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(400, "Not in this room"));
    await userEvent.click(screen.getByRole("button", { name: "Make task" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenLastCalledWith("/rooms/r-launch/messages/m-1/task", {
      title: "Call the printer now",
      assignee_user_id: "u-grace",
    });
    await userEvent.click(screen.getByRole("combobox", { name: "Who does it" }));
    await userEvent.click(await screen.findByRole("option", { name: "Scout" }));
    expect(screen.getByText(/The agent starts now/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Make task" }));
    expect(apiClient.post).toHaveBeenLastCalledWith(expect.anything(), {
      title: "Call the printer now",
      assignee_agent_id: "a-1",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

it("a phone that never agreed to AI hands a message to a person, not to an agent", async () => {
  agreed = false;
  render(<Menu roomId="r-launch" />, { wrapper });
  await userEvent.click(await screen.findByRole("button", { name: "Make a task" }));
  expect(screen.getByRole("button", { name: "Make task" })).toBeEnabled();
  await userEvent.click(screen.getByRole("combobox", { name: "Who does it" }));
  expect(screen.queryByRole("option", { name: "Not mine to run" })).toBeNull();
  await userEvent.click(await screen.findByRole("option", { name: "Scout" }));
  expect(screen.getByText("Agree first")).toBeVisible();
  expect(screen.getByRole("button", { name: "Make task" })).toBeDisabled();
});

describe("the room composer's tools", () => {
  // The composer draws these behind its `+`; here each is a button of its own.
  function Tools(props: Parameters<typeof useComposerTools>[0]) {
    const { actions, dialogs } = useComposerTools(props);
    return (
      <>
        {actions.map((action) => (
          <button key={action.key} type="button" onClick={action.run}>
            {action.label}
          </button>
        ))}
        {dialogs}
      </>
    );
  }
  const tools = (extra: Partial<Parameters<typeof useComposerTools>[0]> = {}) => {
    const onScheduled = vi.fn();
    render(
      <Tools
        roomId="r-launch"
        draft="Good morning"
        mentions={[]}
        hasFiles={false}
        onScheduled={onScheduled}
        {...extra}
      />,
      { wrapper },
    );
    return onScheduled;
  };

  it("ask the room to vote", async () => {
    tools({ draft: "" });
    expect(screen.queryByRole("button", { name: "Send later" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Start a poll" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Question" }), "Lunch?");
    await userEvent.type(screen.getByRole("textbox", { name: "Answer 1" }), "Pizza");
    await userEvent.type(screen.getByRole("textbox", { name: "Answer 2" }), "pizza");
    expect(screen.getByRole("alert")).toHaveTextContent("Two answers are the same.");
    await userEvent.type(screen.getByRole("textbox", { name: "Answer 2" }), " bianca");
    await userEvent.click(screen.getByRole("button", { name: "Add an answer" }));
    await userEvent.click(screen.getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Start poll" }));
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/polls", {
      question: "Lunch?",
      options: ["Pizza", "pizza bianca"],
      multiple: true,
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("send the draft later, naming the people it names", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce([]);
    const onScheduled = tools({ mentions: [{ kind: "member", id: "u-grace", name: "Grace" }] });
    await userEvent.click(screen.getByRole("button", { name: "Send later" }));
    const when = screen.getByLabelText("When");
    fireEvent.change(when, { target: { value: "" } });
    expect(screen.getByRole("button", { name: "Schedule" })).toBeDisabled();
    fireEvent.change(when, { target: { value: "2030-01-02T09:30" } });
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-launch/scheduled", {
      content: "Good morning",
      mentioned_ids: ["u-grace"],
      send_at: new Date("2030-01-02T09:30").toISOString(),
    });
    await waitFor(() => expect(onScheduled).toHaveBeenCalled());
  });

  it("refuse what cannot wait", async () => {
    tools({ hasFiles: true });
    await userEvent.click(screen.getByRole("button", { name: "Send later" }));
    expect(toast.error).toHaveBeenLastCalledWith("A message with files cannot be sent later.");
  });

  it("refuse to ask an agent later", async () => {
    tools({ mentions: [{ kind: "participant", id: "a-1", name: "Scout" }] });
    await userEvent.click(screen.getByRole("button", { name: "Send later" }));
    expect(toast.error).toHaveBeenLastCalledWith(expect.stringContaining("routine"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

const hit = (id: string, excerpt: string, files: string[] = []) => ({
  message_id: id,
  thread_id: null,
  author: ADA,
  agent_id: null,
  written_at: "2026-12-14T09:00:00Z",
  excerpt,
  files,
});

describe("searching one room", () => {
  it("lists messages and files, a page at a time, each opening in its place", async () => {
    answers["/rooms/r-launch/search?q=budget&skip=0"] = {
      items: [hit("m-1", "The budget"), hit("m-2", "", ["budget.pdf"])],
      has_more: true,
    };
    answers["/rooms/r-launch/search?q=budget&skip=2"] = {
      items: [hit("m-3", "An older budget")],
      has_more: false,
    };
    const onClose = vi.fn();
    render(<RoomSearchDialog room={room()} onClose={onClose} />, { wrapper });
    await userEvent.click(screen.getByRole("searchbox"));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "budget" } });
    expect(await screen.findByRole("link", { name: /budget\.pdf/ })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show older" }));
    await userEvent.click(await screen.findByRole("link", { name: /An older budget/ }));
    expect(onClose).toHaveBeenCalled();
  });

  it("says when nothing was found, and offers a failed search again", async () => {
    answers["/rooms/r-launch/search?q=nothing"] = { items: [], has_more: false };
    render(<RoomSearchDialog room={room()} onClose={vi.fn()} />, { wrapper });
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "nothing" } });
    expect(await screen.findByText("Nothing found in this room.")).toBeVisible();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "broken" } });
    const again = await screen.findByRole("button", { name: /Try again|Retry/ });
    answers["/rooms/r-launch/search?q=broken"] = { items: [hit("m-1", "Mended")], has_more: false };
    await userEvent.click(again);
    expect(await screen.findByRole("link", { name: /Mended/ })).toBeVisible();
  });
});

describe("coming back to a room", () => {
  const away = (hours: number, unread: number) =>
    room({
      unread_count: unread,
      last_read_at: new Date(Date.now() - hours * 3_600_000).toISOString(),
    });

  it("sums up a long absence, live where it can be answered", async () => {
    now = activity({ polls: [poll()], tasks: [task()] });
    answers["/rooms/r-launch/catch-up"] = {
      since: "",
      message_count: 12,
      people: [ADA, GRACE],
      agent_ids: [],
      decisions: [mark({ kind: "decision", text: "Ship Friday" })],
      for_you: [hit("m-4", "Ada, can you check?")],
      files: [hit("m-6", "", ["offer.pdf"])],
      polls: [poll()],
      tasks: [task()],
    };
    render(<RoomCatchUp room={away(20, 3)} />, { wrapper });
    const digest = await screen.findByRole("region", { name: "While you were away" });
    expect(within(digest).getByText("12 messages from 2 people")).toBeVisible();
    // The room opens at its newest message, so the digest waits folded above it.
    expect(within(digest).queryByText("Ship Friday")).toBeNull();
    const unfold = within(digest).getByRole("button", { name: /While you were away/ });
    await userEvent.click(unfold);
    for (const shown of ["Ada, can you check?", "Ship Friday", "offer.pdf"])
      expect(within(digest).getByText(shown)).toBeVisible();
    expect(await within(digest).findByText("Lunch?")).toBeVisible();
    expect(within(digest).getByText("Call the printer")).toBeVisible();
    // Following a line leaves the room for the message it leads to.
    await userEvent.click(within(digest).getByRole("link", { name: /Ship Friday/ }));
    expect(unfold).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(within(digest).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region")).toBeNull();
  });

  it("counts an absence nothing else is worth saying of, with nothing to unfold", async () => {
    answers["/rooms/r-launch/catch-up"] = {
      since: "",
      message_count: 12,
      people: [ADA],
      agent_ids: [],
      decisions: [],
      for_you: [],
      files: [],
      polls: [],
      tasks: [],
    };
    render(<RoomCatchUp room={away(20, 3)} />, { wrapper });
    const digest = await screen.findByRole("region", { name: "While you were away" });
    expect(within(digest).getAllByRole("button")).toHaveLength(1);
  });

  it.each([
    ["never opened", room({ unread_count: 40 })],
    ["read to the end", away(200, 0)],
    ["a short look away", away(1, 3)],
  ])("asks for no digest: %s", async (_why, opened) => {
    render(<RoomCatchUp room={opened} />, { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));
    expect(apiClient.get).not.toHaveBeenCalledWith(expect.stringContaining("catch-up"));
  });
});

describe("an agent at work in the room", () => {
  const writer = { ...SCOUT, id: "a-2", name: "Writer" } as Agent;

  it("shows who has the work and who is next, with nothing to press", () => {
    render(<RoomWorkBar holder={SCOUT} next={[writer]} />, { wrapper });
    expect(screen.getByText("Scout is working")).toBeVisible();
    expect(screen.getByText("Writer")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
