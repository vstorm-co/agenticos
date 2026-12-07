import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ContextHelp } from "./context-help";

it("discloses guidance by keyboard and returns focus when dismissed", async () => {
  const user = userEvent.setup();
  render(<ContextHelp>Instructions for this page</ContextHelp>);
  expect(screen.queryByText("Instructions for this page")).not.toBeInTheDocument();
  const trigger = screen.getByRole("button", { name: "More information" });
  trigger.focus();
  await user.keyboard("{Enter}");
  expect(await screen.findByText("Instructions for this page")).toBeVisible();
  await user.keyboard("{Escape}");
  expect(screen.queryByText("Instructions for this page")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
});

afterEach(() => vi.useRealTimers());

it("opens while a mouse rests on the mark, keeps the focus, and closes once it leaves", () => {
  vi.useFakeTimers();
  render(
    <>
      <input aria-label="Name" />
      <ContextHelp>What this page is for</ContextHelp>
    </>,
  );
  const field = screen.getByRole("textbox", { name: "Name" });
  field.focus();
  const mark = screen.getByRole("button", { name: "More information" });

  // A pass over the mark is not a question.
  fireEvent.pointerEnter(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(200));
  fireEvent.pointerLeave(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(500));
  expect(screen.queryByText("What this page is for")).toBeNull();

  fireEvent.pointerEnter(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(300));
  expect(screen.getByText("What this page is for")).toBeVisible();
  expect(field).toHaveFocus();

  fireEvent.pointerLeave(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(250));
  expect(screen.queryByText("What this page is for")).toBeNull();
});

it("stays open once the mark it opened under is clicked, and a tap never opens it by hovering", () => {
  vi.useFakeTimers();
  render(<ContextHelp>What this page is for</ContextHelp>);
  const mark = screen.getByRole("button", { name: "More information" });

  fireEvent.pointerEnter(mark, { pointerType: "touch" });
  act(() => vi.advanceTimersByTime(400));
  expect(screen.queryByText("What this page is for")).toBeNull();

  fireEvent.pointerEnter(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(300));
  fireEvent.click(mark);
  fireEvent.pointerLeave(mark, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(500));
  expect(screen.getByText("What this page is for")).toBeVisible();
});
