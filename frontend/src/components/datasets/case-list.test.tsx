import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { DatasetCase } from "@/types/datasets";
import { CaseList } from "./case-list";

vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

const item: DatasetCase = {
  id: "r1",
  case_id: "c1",
  input: "Private question",
  reference_answer: "Private answer",
  counter_example: null,
  history: [],
  expected_tool_calls: [],
  order_mode: "any",
  checks: [],
  tags: ["private-tag"],
  note: null,
  source: "conversation",
  source_run_id: null,
  source_conversation_id: null,
  source_message_id: null,
  source_document_id: null,
  created_by_user_id: null,
  created_at: "2026-11-03T00:00:00Z",
};

it("opens a question, and offers removing it only to an editor", async () => {
  const open = vi.fn();
  const remove = vi.fn();
  const add = vi.fn();
  const { rerender } = render(<CaseList cases={[item]} onOpen={open} />);
  await userEvent.click(screen.getByRole("button", { name: /Private question/ }));
  expect(open).toHaveBeenCalledExactlyOnceWith(item);
  expect(screen.queryByRole("button", { name: /More actions/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Add another question" })).toBeNull();

  rerender(<CaseList cases={[item]} onOpen={open} onRemove={remove} onAdd={add} />);
  const more = { name: "More actions for Private question" };
  await userEvent.click(screen.getByRole("button", more));
  await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
  expect(remove).toHaveBeenCalledWith(item);
  expect(open).toHaveBeenCalledTimes(1);
  await userEvent.click(screen.getByRole("button", more));
  await userEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
  expect(open).toHaveBeenCalledTimes(2);
  await userEvent.click(screen.getByRole("button", { name: "Add another question" }));
  expect(add).toHaveBeenCalledOnce();
});

it("marks the open question and how each was answered, and numbers the rest", () => {
  render(
    <CaseList
      cases={[item, { ...item, id: "r2", case_id: "c2", input: "Second" }]}
      offset={50}
      activeCaseId="c2"
      answers={new Map([["c1", { agentId: "a", passed: true, answer: "ok", error: null }]])}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.getByRole("img", { name: "Right" })).toBeInTheDocument();
  expect(screen.getByText("52")).toBeInTheDocument();
  expect(screen.getByRole("button", { current: true })).toHaveTextContent("Second");
});

it("never shows a masked question, and says why an anonymised one is left out", () => {
  render(
    <CaseList
      cases={[
        { ...item, masked: true },
        { ...item, id: "r2", case_id: "c2", anonymised_at: "2026-11-03T00:00:00Z" },
      ]}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.queryByText(/Private question/)).toBeNull();
  expect(
    screen.getByRole("button", { name: /Source unavailable or origin unverified/ }),
  ).toBeInTheDocument();
  expect(screen.getByText(/Eval runs leave it out until you rewrite it/)).toBeInTheDocument();
});

it("keeps the place of the rows while they load", () => {
  render(<CaseList cases={[]} loading onOpen={vi.fn()} />);
  const list = screen.getByRole("list", { name: "Cases" });
  expect(list).toHaveAttribute("aria-busy", "true");
  expect(list.children).toHaveLength(6);
});
