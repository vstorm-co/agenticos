import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Button } from "./button";
import { IconTooltip, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./tooltip";

afterEach(() => vi.useRealTimers());

it("delays the first hint and opens the next hint immediately within the same group", () => {
  vi.useFakeTimers();
  render(
    <TooltipProvider>
      {["First", "Second"].map((name) => (
        <Tooltip key={name}>
          <TooltipTrigger>{name}</TooltipTrigger>
          <TooltipContent>{name} hint</TooltipContent>
        </Tooltip>
      ))}
    </TooltipProvider>,
  );
  fireEvent.pointerMove(screen.getByRole("button", { name: "First" }), { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(349));
  expect(screen.queryByRole("tooltip")).toBeNull();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByRole("tooltip")).toHaveTextContent("First hint");
  fireEvent.pointerDown(screen.getByRole("button", { name: "First" }), { pointerType: "mouse" });
  fireEvent.pointerMove(screen.getByRole("button", { name: "Second" }), { pointerType: "mouse" });
  expect(screen.getByRole("tooltip")).toHaveTextContent("Second hint");
});

describe("icon buttons", () => {
  const hover = (element: HTMLElement) => {
    fireEvent.pointerEnter(element, { pointerType: "mouse" });
    fireEvent.pointerMove(element, { pointerType: "mouse" });
    act(() => vi.advanceTimersByTime(400));
  };

  it("names an icon-only button in a tooltip from its label", () => {
    vi.useFakeTimers();
    render(
      <TooltipProvider>
        <Button size="icon" aria-label="Archive">
          <svg aria-hidden />
        </Button>
      </TooltipProvider>,
    );
    hover(screen.getByRole("button", { name: "Archive" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Archive");
  });

  it("prefers a title, and never also leaves the browser's own title", () => {
    vi.useFakeTimers();
    render(
      <Button size="icon" aria-label="Copy" title="Copy the link">
        <svg aria-hidden />
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Copy" });
    expect(button).not.toHaveAttribute("title");
    expect(button).toHaveAccessibleDescription("Copy the link");
    hover(button);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Copy the link");
  });

  it("keeps a disabled button's title, its reason, without remounting the button", () => {
    vi.useFakeTimers();
    const { rerender } = render(
      <Button size="icon" aria-label="Listen" title="Choose a key first" disabled>
        <svg aria-hidden />
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Listen" });
    expect(button).toHaveAttribute("title", "Choose a key first");
    hover(button);
    expect(screen.queryByRole("tooltip")).toBeNull();

    rerender(
      <Button size="icon" aria-label="Listen" title="Choose a key first">
        <svg aria-hidden />
      </Button>,
    );
    expect(screen.getByRole("button", { name: "Listen" })).toBe(button);
    expect(button).not.toHaveAttribute("title");
  });

  it("leaves a button with words, an opted-out one and an already labelled one alone", () => {
    vi.useFakeTimers();
    render(
      <TooltipProvider>
        <Button aria-label="Save draft">Save</Button>
        <Button size="icon" aria-label="Close" tooltip={false}>
          <svg aria-hidden />
        </Button>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button size="icon" aria-label="Pin">
              <svg aria-hidden />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Pin to the top</TooltipContent>
        </Tooltip>
      </TooltipProvider>,
    );
    hover(screen.getByRole("button", { name: "Save draft" }));
    hover(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("tooltip")).toBeNull();
    hover(screen.getByRole("button", { name: "Pin" }));
    expect(screen.getAllByRole("tooltip")).toHaveLength(1);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pin to the top");
  });

  it("opens for keyboard focus, not for focus a script moved there", () => {
    vi.useFakeTimers();
    render(
      <TooltipProvider>
        <IconTooltip label="Next tip">
          <button type="button" aria-label="Next tip" />
        </IconTooltip>
      </TooltipProvider>,
    );
    const button = screen.getByRole("button", { name: "Next tip" });
    fireEvent.pointerDown(document.body);
    act(() => button.focus());
    act(() => vi.advanceTimersByTime(400));
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => button.blur());
    fireEvent.keyDown(document.body, { key: "Tab" });
    act(() => button.focus());
    act(() => vi.advanceTimersByTime(400));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Next tip");
  });

  it("stays closed for focus handed back after Escape, under a resting pointer too", () => {
    vi.useFakeTimers();
    render(
      <TooltipProvider>
        <IconTooltip label="Search models">
          <button type="button" aria-label="Search models" />
        </IconTooltip>
      </TooltipProvider>,
    );
    const button = screen.getByRole("button", { name: "Search models" });
    // Clicked open a search, and the pointer stays where it clicked.
    fireEvent.pointerEnter(button, { pointerType: "mouse" });
    fireEvent.pointerDown(button, { pointerType: "mouse" });
    fireEvent.pointerUp(document, { pointerType: "mouse" });
    act(() => button.blur());
    // Escape closes the search and its handler returns focus to the button.
    fireEvent.keyDown(document.body, { key: "Escape" });
    act(() => button.focus());
    act(() => vi.advanceTimersByTime(400));
    // Open, the tooltip would take the next Escape meant for the panel.
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});
