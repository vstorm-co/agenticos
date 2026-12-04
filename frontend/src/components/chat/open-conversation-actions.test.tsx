import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Conversation } from "@/types";
import { OpenConversationActions, useOpenConversationDialogs } from "./open-conversation-actions";

const actions = vi.hoisted(() => ({
  renameConversation: vi.fn(),
  setFavourite: vi.fn(),
  archiveConversation: vi.fn(),
  unarchiveConversation: vi.fn(),
  deleteConversation: vi.fn(),
}));
vi.mock("@/hooks", () => ({ useConversations: () => actions }));
const setStatus = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-conversation-board", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-conversation-board")>()),
  useSetWorkStatus: () => ({ mutate: setStatus }),
}));
vi.mock("./share-dialog", () => ({
  ShareDialog: ({ conversationId }: { conversationId: string }) => (
    <div role="dialog" aria-label="Fixture share">
      {conversationId}
    </div>
  ),
}));
vi.mock("./conversation-sidebar", () => ({
  RenameConversationForm: ({
    value,
    onChange,
    onSubmit,
  }: {
    value: string;
    onChange: (value: string) => void;
    onSubmit: () => void;
  }) => (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <input aria-label="Fixture title" value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="submit">Fixture save</button>
    </form>
  ),
}));

const conversation = (overrides: Partial<Conversation> = {}): Conversation =>
  ({
    id: "c1",
    title: "Quarterly plan",
    is_archived: false,
    is_favourite: false,
    project_id: null,
    ...overrides,
  }) as Conversation;

beforeEach(() => vi.clearAllMocks());

function Actions({
  value = conversation(),
  onDone,
  phone,
}: {
  value?: Conversation;
  onDone?: () => void;
  phone?: boolean;
}) {
  const dialogs = useOpenConversationDialogs(value);
  return (
    <>
      <OpenConversationActions
        conversation={value}
        onRename={dialogs.rename}
        onShare={dialogs.share}
        onDone={onDone}
        phone={phone}
      />
      {dialogs.dialogs}
    </>
  );
}

const labels = () =>
  Array.from(
    document.querySelectorAll<HTMLElement>("[data-open-conversation-actions] button"),
    (button) => button.textContent,
  );

it("lists the row menu's actions in its order, Delete after a separator", () => {
  render(<Actions />);
  expect(labels()).toEqual(["Rename", "Share", "Status", "Favourite", "Archive", "Delete"]);
  const separator = screen.getByRole("separator");
  expect(
    separator.compareDocumentPosition(screen.getByRole("button", { name: "Delete" })) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("closes the panel before opening the share and rename dialogs it holds no longer", async () => {
  const onDone = vi.fn();
  render(<Actions onDone={onDone} />);

  await userEvent.click(screen.getByRole("button", { name: "Share" }));
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("dialog", { name: "Fixture share" })).toHaveTextContent("c1");

  await userEvent.click(screen.getByRole("button", { name: "Rename" }));
  expect(onDone).toHaveBeenCalledTimes(2);
  const title = screen.getByRole("textbox", { name: "Fixture title" });
  await userEvent.clear(title);
  await userEvent.type(title, "  Q3 plan ");
  await userEvent.click(screen.getByRole("button", { name: "Fixture save" }));
  expect(actions.renameConversation).toHaveBeenCalledWith("c1", "Q3 plan");
});

it("does not rename to the same title", async () => {
  render(<Actions />);
  await userEvent.click(screen.getByRole("button", { name: "Rename" }));
  await userEvent.click(screen.getByRole("button", { name: "Fixture save" }));
  expect(actions.renameConversation).not.toHaveBeenCalled();
});

it("stars, archives, restores and deletes, and lets the menu close after each", async () => {
  const onDone = vi.fn();
  const { rerender } = render(<Actions onDone={onDone} />);
  await userEvent.click(screen.getByRole("button", { name: "Favourite" }));
  expect(actions.setFavourite).toHaveBeenCalledWith("c1", true);
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  expect(actions.archiveConversation).toHaveBeenCalledWith("c1");

  rerender(<Actions value={conversation({ is_archived: true })} onDone={onDone} />);
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  expect(actions.unarchiveConversation).toHaveBeenCalledWith("c1");

  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(actions.deleteConversation).toHaveBeenCalledWith("c1");
  expect(onDone).toHaveBeenCalledTimes(4);
});

it("offers no share for a project's chat, and an unstar for a starred one", () => {
  render(<Actions value={conversation({ project_id: "p1", is_favourite: true })} />);
  expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Remove from favourites" })).toBeVisible();
});

it("sets the open conversation's status and clears it again", async () => {
  const onDone = vi.fn();
  const { rerender } = render(<Actions onDone={onDone} />);

  await userEvent.click(screen.getByRole("button", { name: "Status" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "In progress" }));
  expect(setStatus).toHaveBeenCalledWith({ id: "c1", status: "in_progress" });
  expect(onDone).toHaveBeenCalledTimes(1);

  rerender(<Actions value={conversation({ work_status: "in_progress" })} />);
  await userEvent.click(screen.getByRole("button", { name: "Status" }));
  expect(screen.getByRole("menuitemradio", { name: "In progress" })).toBeChecked();
  await userEvent.click(screen.getByRole("menuitemradio", { name: "No status" }));
  expect(setStatus).toHaveBeenLastCalledWith({ id: "c1", status: null });
});

it("puts Delete in a group of its own on a phone", () => {
  render(<Actions phone />);
  const groups = document.querySelectorAll("[data-action-sheet-group]");
  expect(groups).toHaveLength(2);
  expect(within(groups[1] as HTMLElement).getByRole("button")).toHaveTextContent("Delete");
});
