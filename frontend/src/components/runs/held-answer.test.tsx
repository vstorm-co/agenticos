import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ANSWER_UNDO_MS } from "@/lib/answer-undo";

import { HeldRow, UndoAnswer, useHeldAnswer } from "./held-answer";

const sent = vi.fn();

function Row({ name, deciding = false }: { name: string; deciding?: boolean }) {
  const answer = useHeldAnswer(deciding);
  return (
    <li>
      <HeldRow answer={answer}>
        <div data-approval-actions>
          <UndoAnswer answer={answer} />
          {answer.held === null && (
            <>
              <button onClick={() => answer.hold(true, () => sent(name, true))}>Yes {name}</button>
              <button onClick={() => answer.hold(false, () => sent(name, false))}>No {name}</button>
            </>
          )}
        </div>
      </HeldRow>
    </li>
  );
}

const press = (name: string | RegExp) => {
  const button = screen.getByRole("button", { name });
  button.focus();
  fireEvent.click(button);
};
const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

beforeEach(() => {
  sent.mockReset();
  vi.useFakeTimers();
});
afterEach(() => void vi.useRealTimers());

it("sends an answer only once it can no longer be undone", () => {
  render(<Row name="a" />);
  press("Yes a");
  expect(screen.getByRole("status")).toHaveTextContent("Approved");
  wait(ANSWER_UNDO_MS - 1);
  expect(sent).not.toHaveBeenCalled();
  wait(1);
  expect(sent).toHaveBeenCalledExactlyOnceWith("a", true);
});

it("takes an answer back without sending anything", () => {
  render(<Row name="a" />);
  press("No a");
  expect(screen.getByRole("status")).toHaveTextContent("Rejected");
  press(/Undo/);
  wait(ANSWER_UNDO_MS * 2);
  expect(sent).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Yes a" })).toBeVisible();
});

it("sends what was answered once when the row or the page goes away", () => {
  const { unmount } = render(<Row name="a" />);
  press("Yes a");
  unmount();
  expect(sent).toHaveBeenCalledExactlyOnceWith("a", true);

  render(<Row name="b" />);
  press("No b");
  fireEvent(window, new Event("pagehide"));
  wait(ANSWER_UNDO_MS);
  expect(sent).toHaveBeenCalledTimes(2);
});

it("keeps the keyboard on the undo, then on the next request", () => {
  render(
    <ul>
      <Row name="a" />
      <Row name="b" />
    </ul>,
  );
  press("Yes a");
  expect(screen.getByRole("button", { name: /Undo/ })).toHaveFocus();
  wait(ANSWER_UNDO_MS);
  expect(screen.getByRole("button", { name: "Yes b" })).toHaveFocus();
});

it("asks again when the answer was refused", () => {
  const { rerender } = render(<Row name="a" />);
  press("Yes a");
  wait(ANSWER_UNDO_MS);
  rerender(<Row name="a" deciding />);
  expect(screen.queryByRole("button", { name: "Yes a" })).toBeNull();
  rerender(<Row name="a" />);
  wait(400);
  expect(screen.getByRole("button", { name: "Yes a" })).toBeVisible();
});
