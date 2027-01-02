import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SelectionReply } from "./selection-reply";

function box(partial: Partial<DOMRect>): DOMRect {
  const top = partial.top ?? 0;
  const left = partial.left ?? 0;
  const bottom = partial.bottom ?? top;
  const right = partial.right ?? left;
  return {
    x: left,
    y: top,
    top,
    left,
    bottom,
    right,
    width: right - left,
    height: bottom - top,
    toJSON() {
      return {};
    },
  } as DOMRect;
}

function Host({ onReply }: { onReply: (passage: string) => void }) {
  const host = useRef<HTMLDivElement>(null);
  return (
    <div data-chat-scroller="">
      <div ref={host}>
        <p data-message-text>Working on the plan</p>
        <div data-message-text>
          <p>Plan: step one</p>
          <p>Then step two about dates</p>
          <p>Finally, step three</p>
        </div>
        <SelectionReply host={host} enabled onReply={onReply} />
      </div>
    </div>
  );
}

function select(passage: string) {
  const body = screen.getByText(/step two about dates/);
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
    fireEvent.keyDown(document.querySelector("[data-message-text]")!.parentElement!, {
      key: "Escape",
    });
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();
  });

  it("moves the caret to a middle paragraph and quotes only the selected words", async () => {
    const onReply = vi.fn();
    render(<Host onReply={onReply} />);
    const paragraph = screen.getByText(/step two about dates/);
    const body = paragraph.parentElement!;
    const node = paragraph.firstChild!;
    const selected = window.getSelection()!;
    await userEvent.tab();
    await userEvent.tab();
    expect(body).toHaveFocus();
    selected.removeAllRanges();
    expect(selected.isCollapsed).toBe(true);

    // jsdom has no layout-based caret navigation. Apply the requested movement
    // to the real DOM selection, which the Reply action reads.
    const modify = vi.fn((action: string, direction: string, unit: string) => {
      if (action === "move" && direction === "forward" && unit === "line") {
        expect(selected.anchorNode).toBe(body);
        selected.collapse(node, 0);
      } else if (action === "move" && direction === "right" && unit === "character") {
        selected.collapse(node, selected.focusOffset + 1);
      } else if (action === "extend" && direction === "right" && unit === "character") {
        selected.extend(node, selected.focusOffset + 1);
      }
    });
    Object.defineProperty(selected, "modify", { value: modify, configurable: true });
    try {
      await userEvent.keyboard("{ArrowDown}{ArrowRight>5/}");
      expect(selected.anchorNode).toBe(node);
      expect(selected.anchorOffset).toBe(5);
      expect(selected.isCollapsed).toBe(true);
      await userEvent.keyboard("{Shift>}{ArrowRight>8/}{/Shift}");
      expect(selected.toString()).toBe("step two");
      expect(screen.getByRole("button", { name: "Reply to selected text" })).toBeInTheDocument();
      await userEvent.keyboard("{Enter}");
      expect(onReply).toHaveBeenCalledWith("step two");
    } finally {
      Reflect.deleteProperty(selected, "modify");
    }
  });

  it("keeps Reply inside the visible pane when a long selection starts above it", () => {
    Range.prototype.getBoundingClientRect = () =>
      box({ top: -220, left: 24, bottom: 250, right: 200 });
    render(<Host onReply={vi.fn()} />);
    const scroller = document.querySelector("[data-chat-scroller]")!;
    const host = scroller.firstElementChild as HTMLElement;
    scroller.getBoundingClientRect = () => box({ top: 0, left: 0, bottom: 600, right: 360 });
    host.getBoundingClientRect = () => box({ top: -300, left: 16, bottom: 900, right: 344 });

    select("step two about dates");
    const reply = screen.getByRole("button", { name: "Reply to selected text" });
    const top = Number.parseFloat(reply.style.top);
    const viewportTop = -300 + top;
    expect(viewportTop).toBeGreaterThanOrEqual(0);
    expect(viewportTop).toBeLessThan(600);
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

  it("offers nothing for a selection scrolled out of the visible pane", () => {
    render(<Host onReply={vi.fn()} />);
    select("step two about dates");
    Range.prototype.getBoundingClientRect = () => box({ top: -80, bottom: -20, right: 80 });
    fireEvent(document, new Event("selectionchange"));
    expect(screen.queryByRole("button", { name: "Reply to selected text" })).toBeNull();
  });

  it("waits for a message that is not on the page yet", () => {
    function Detached() {
      const host = useRef<HTMLDivElement>(null);
      return <SelectionReply host={host} enabled onReply={vi.fn()} />;
    }
    const { container } = render(<Detached />);
    fireEvent(document, new Event("selectionchange"));
    expect(container).toBeEmptyDOMElement();
  });

  it("leaves the arrow keys alone where the browser has no selection", () => {
    render(<Host onReply={vi.fn()} />);
    const none = vi.spyOn(window, "getSelection").mockReturnValue(null);
    try {
      const body = screen.getByText(/step two about dates/).parentElement!;
      // `fireEvent` answers false only when the handler took the key for itself.
      expect(fireEvent.keyDown(body, { key: "ArrowRight" })).toBe(true);
    } finally {
      none.mockRestore();
    }
  });

  it("keeps the selection inside its message when a key would carry it out", () => {
    render(<Host onReply={vi.fn()} />);
    select("step two");
    const node = screen.getByText(/step two about dates/).firstChild!;
    const body = node.parentElement!.parentElement!;
    const other = screen.getByText("Working on the plan").firstChild!;
    const selected = window.getSelection()!;
    Object.defineProperty(selected, "modify", {
      value: () => selected.extend(other, 0),
      configurable: true,
    });
    try {
      fireEvent.keyDown(body, { key: "ArrowUp", shiftKey: true });
      expect(body.contains(selected.focusNode)).toBe(true);
      expect(selected.toString()).toBe("step two");
    } finally {
      Reflect.deleteProperty(selected, "modify");
    }
  });
});
