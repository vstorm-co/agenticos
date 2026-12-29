import { act, render, screen } from "@testing-library/react";
import { useRemovalStore } from "@/stores/removal-store";
import { toast } from "sonner";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Conversation } from "@/types";
import { OpenConversationActions, useOpenConversationDialogs } from "./open-conversation-actions";

const actions = vi.hoisted(() => ({
  renameConversation: vi.fn(),
  setFavourite: vi.fn(),
  archiveConversation: vi.fn(),
  unarchiveConversation: vi.fn(),
  deleteConversation: vi.fn(async () => undefined),
}));
vi.mock("sonner", () => ({ toast: vi.fn() }));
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

it("draws the row menu's actions as tiles in its order, Delete last", () => {
  render(<Actions />);
  expect(labels()).toEqual(["Rename", "Share", "Status", "Favourite", "Archive", "Delete"]);
  // One row while every name fits; jsdom measures each as fitting.
  expect(document.querySelector("[data-open-conversation-actions]")).toHaveAttribute(
    "data-columns",
    "6",
  );
});

it("names the current status on its tile", () => {
  render(<Actions value={conversation({ work_status: "in_progress" })} />);
  expect(screen.getByRole("button", { name: "Status: In progress" })).toHaveTextContent(
    "In progress",
  );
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
  expect(actions.deleteConversation).not.toHaveBeenCalled();
  act(() => useRemovalStore.getState().flush());
  expect(actions.deleteConversation).toHaveBeenCalledWith("c1");
  expect(onDone).toHaveBeenCalledTimes(4);
});

it("offers no share for a project's chat, and marks a starred one", async () => {
  render(<Actions value={conversation({ project_id: "p1", is_favourite: true })} />);
  expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
  const star = screen.getByRole("button", { name: "Favourite" });
  expect(star).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(star);
  expect(actions.setFavourite).toHaveBeenCalledWith("c1", false);
});

it("sets the open conversation's status and clears it again", async () => {
  const onDone = vi.fn();
  const { rerender } = render(<Actions onDone={onDone} />);

  await userEvent.click(screen.getByRole("button", { name: "Status" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "In progress" }));
  expect(setStatus).toHaveBeenCalledWith({ id: "c1", status: "in_progress" });
  expect(onDone).toHaveBeenCalledTimes(1);

  rerender(<Actions value={conversation({ work_status: "in_progress" })} />);
  await userEvent.click(screen.getByRole("button", { name: "Status: In progress" }));
  expect(screen.getByRole("menuitemradio", { name: "In progress" })).toBeChecked();
  await userEvent.click(screen.getByRole("menuitemradio", { name: "No status" }));
  expect(setStatus).toHaveBeenLastCalledWith({ id: "c1", status: null });
});

it("keeps phone sharing and status in reach and reveals other actions on demand", async () => {
  render(<Actions phone />);
  expect(screen.getByRole("button", { name: "Share" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Status" })).toBeVisible();
  const more = screen.getByText("More actions");
  expect(more.closest("details")).not.toHaveAttribute("open");
  await userEvent.click(more);
  expect(more.closest("details")).toHaveAttribute("open");
  expect(screen.getByRole("button", { name: "Rename" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));
  expect(actions.archiveConversation).toHaveBeenCalledWith("c1");
});

it("offers to take a delete back, for a list that is out of sight", async () => {
  render(<Actions />);
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  const [said, options] = vi.mocked(toast).mock.lastCall as unknown as [
    string,
    { action: { onClick: () => void } },
  ];
  expect(said).toMatch(/deleted$/);
  act(() => options.action.onClick());
  act(() => useRemovalStore.getState().flush());
  expect(actions.deleteConversation).not.toHaveBeenCalled();
});
