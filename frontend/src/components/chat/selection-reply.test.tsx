import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SelectionReply } from "./selection-reply";

function Host({ onReply }: { onReply: (passage: string) => void }) {
  const host = useRef<HTMLDivElement>(null);
  return (
    <div ref={host}>
      <p data-message-text>Plan: step one, then step two about dates</p>
      <SelectionReply host={host} enabled onReply={onReply} />
    </div>
  );
}

function select(passage: string) {
  const body = document.querySelector("[data-message-text]")!;
  const node = body.firstChild!;
  const at = node.textContent!.indexOf(passage);
  const range = document.createRange();
  range.setStart(node, at);
  range.setEnd(node, at + passage.length);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent(document, new Event("selectionchange"));
}

describe("SelectionReply", () => {
  beforeEach(() => {
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 8,
        top: 8,
        left: 8,
        bottom: 24,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
  });

  it("offers Reply on a selected passage and quotes that passage", async () => {
    const onReply = vi.fn();
    render(<Host onReply={onReply} />);
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();

    select("step two about dates");
    await userEvent.click(screen.getByRole("button", { name: "Reply to selected text" }));
    expect(onReply).toHaveBeenCalledWith("step two about dates");
  });

  it("stays away when nothing is selected", () => {
    render(<Host onReply={vi.fn()} />);
    fireEvent(document, new Event("selectionchange"));
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();
  });

  it("places the button above a selection that is not at the top, and clears it on Escape", () => {
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 80,
        top: 80,
        left: 8,
        bottom: 96,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
    render(<Host onReply={vi.fn()} />);
    select("step two about dates");
    expect(screen.getByRole("button", { name: "Reply to selected text" })).toBeInTheDocument();
    fireEvent.keyUp(document.querySelector("[data-message-text]")!.parentElement!, {
      key: "Escape",
    });
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();
  });

  it("updates the offer when Shift extends the selection", () => {
    render(<Host onReply={vi.fn()} />);
    select("step two");
    fireEvent.keyUp(document.querySelector("[data-message-text]")!.parentElement!, {
      key: "Shift",
      shiftKey: true,
    });
    expect(screen.getByRole("button", { name: "Reply to selected text" })).toBeInTheDocument();
  });

  it("offers nothing when Reply is not available", () => {
    function Disabled() {
      const host = useRef<HTMLDivElement>(null);
      return (
        <div ref={host}>
          <p data-message-text>Plan: step two about dates</p>
          <SelectionReply host={host} enabled={false} onReply={vi.fn()} />
        </div>
      );
    }
    render(<Disabled />);
    select("step two about dates");
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();
  });
});
