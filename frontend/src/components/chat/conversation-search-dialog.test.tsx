import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ConversationSearchDialog } from "./conversation-search-dialog";

const warsaw = {
  id: "c-1",
  title: "Warsaw trip",
  updated_at: "2026-11-19T10:00:00Z",
  snippet: "Visit **Warsaw** <script>literal</script>",
  hits: 2,
};
const state = vi.hoisted(() => ({
  isError: false,
  refetch: vi.fn(),
  items: [] as Record<string, unknown>[],
}));
vi.mock("@/hooks", () => ({
  useConversationSearch: () => ({
    data: { items: state.items },
    isFetching: false,
    isError: state.isError,
    refetch: state.refetch,
  }),
}));
vi.mock("@/components/ui/list-controls", () => ({ useDebounced: (value: string) => value }));
beforeEach(() => {
  state.isError = false;
  state.items = [warsaw];
  vi.clearAllMocks();
});

it("shows highlighted excerpts as safe text and opens a result with the keyboard", async () => {
  const onSelect = vi.fn();
  render(<ConversationSearchDialog open onOpenChange={vi.fn()} onSelect={onSelect} />);
  await userEvent.type(screen.getByRole("combobox"), "Warsaw");
  expect(screen.getByRole("option").querySelectorAll("mark")).toHaveLength(2);
  expect(screen.getByRole("option").querySelector("script")).toBeNull();
  expect(screen.getByText(/<script>literal/)).toBeInTheDocument();
  expect(screen.getByText("2 matching messages")).toBeInTheDocument();
  await userEvent.keyboard("{ArrowDown}{Enter}");
  expect(onSelect).toHaveBeenCalledWith("c-1");
});

it("keeps a failed search explicit and offers a retry", async () => {
  state.isError = true;
  render(<ConversationSearchDialog open onOpenChange={vi.fn()} onSelect={vi.fn()} />);
  expect(screen.getByRole("alert")).toHaveTextContent("Could not search conversations");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("retries with Enter without selecting a cached result", async () => {
  state.isError = true;
  const user = userEvent.setup();
  const onSelect = vi.fn();
  render(<ConversationSearchDialog open onOpenChange={vi.fn()} onSelect={onSelect} />);
  await user.type(screen.getByRole("combobox"), "Warsaw");
  expect(screen.getByRole("option")).toBeVisible();
  screen.getByRole("button", { name: "Retry" }).focus();
  await user.keyboard("{Enter}");
  expect(state.refetch).toHaveBeenCalledOnce();
  expect(onSelect).not.toHaveBeenCalled();
});

it("leaves out an excerpt that only repeats the title", async () => {
  state.items = [
    { id: "c-2", title: "hej", updated_at: "2026-11-19T10:00:00Z", snippet: "**hej**" },
  ];
  render(<ConversationSearchDialog open onOpenChange={vi.fn()} onSelect={vi.fn()} />);
  await userEvent.type(screen.getByRole("combobox"), "hej");
  expect(screen.getByRole("option").querySelectorAll("p")).toHaveLength(0);
});

it("draws the face of the agent that answered, not a generic chat icon", async () => {
  state.items = [
    {
      ...warsaw,
      agents: [{ id: "a-1", slug: "support", name: "Support", has_avatar: false }],
    },
  ];
  render(<ConversationSearchDialog open onOpenChange={vi.fn()} onSelect={vi.fn()} />);
  await userEvent.type(screen.getByRole("combobox"), "Warsaw");
  expect(screen.getByRole("option").querySelector('[title="Support"]')).not.toBeNull();
});
