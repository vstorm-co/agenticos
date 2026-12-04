import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Conversation } from "@/types";
import { OpenConversationActions } from "./open-conversation-actions";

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

it("shares, stars and renames the open conversation from the chat", async () => {
  const onDone = vi.fn();
  render(<OpenConversationActions conversation={conversation()} onDone={onDone} />);

  await userEvent.click(screen.getByRole("button", { name: "Favourite" }));
  expect(actions.setFavourite).toHaveBeenCalledWith("c1", true);
  expect(onDone).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole("button", { name: "Share" }));
  expect(screen.getByRole("dialog", { name: "Fixture share" })).toHaveTextContent("c1");

  await userEvent.click(screen.getByRole("button", { name: "Rename" }));
  const title = screen.getByRole("textbox", { name: "Fixture title" });
  await userEvent.clear(title);
  await userEvent.type(title, "  Q3 plan ");
  await userEvent.click(screen.getByRole("button", { name: "Fixture save" }));
  expect(actions.renameConversation).toHaveBeenCalledWith("c1", "Q3 plan");
  expect(onDone).toHaveBeenCalledTimes(1);
});

it("does not rename to the same title", async () => {
  render(<OpenConversationActions conversation={conversation()} />);
  await userEvent.click(screen.getByRole("button", { name: "Rename" }));
  await userEvent.click(screen.getByRole("button", { name: "Fixture save" }));
  expect(actions.renameConversation).not.toHaveBeenCalled();
});

it("archives, restores and deletes, and lets the menu close after each", async () => {
  const onDone = vi.fn();
  const { rerender } = render(
    <OpenConversationActions conversation={conversation()} onDone={onDone} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  expect(actions.archiveConversation).toHaveBeenCalledWith("c1");

  rerender(
    <OpenConversationActions conversation={conversation({ is_archived: true })} onDone={onDone} />,
  );
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  expect(actions.unarchiveConversation).toHaveBeenCalledWith("c1");

  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(actions.deleteConversation).toHaveBeenCalledWith("c1");
  expect(onDone).toHaveBeenCalledTimes(3);
});

it("offers no share for a project's chat, and an unstar for a starred one", () => {
  render(
    <OpenConversationActions
      conversation={conversation({ project_id: "p1", is_favourite: true })}
    />,
  );
  expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Remove from favourites" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

it("sets the open conversation's status and clears it again", async () => {
  const onDone = vi.fn();
  const { rerender } = render(
    <OpenConversationActions conversation={conversation()} onDone={onDone} />,
  );

  await userEvent.click(screen.getByRole("button", { name: "Status" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "In progress" }));
  expect(setStatus).toHaveBeenCalledWith({ id: "c1", status: "in_progress" });
  expect(onDone).toHaveBeenCalledTimes(1);

  rerender(<OpenConversationActions conversation={conversation({ work_status: "in_progress" })} />);
  await userEvent.click(screen.getByRole("button", { name: "In progress" }));
  expect(screen.getByRole("menuitemradio", { name: "In progress" })).toBeChecked();
  await userEvent.click(screen.getByRole("menuitemradio", { name: "No status" }));
  expect(setStatus).toHaveBeenLastCalledWith({ id: "c1", status: null });
});
