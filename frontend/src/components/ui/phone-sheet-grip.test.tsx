import { createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";

import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem } from "./dropdown-menu";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "./sheet";

const haptic = vi.hoisted(() => vi.fn());
vi.mock("@/lib/mobile/haptics", () => ({ haptic }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => true }));

function Form({ locked = false, centered = false }: { locked?: boolean; centered?: boolean }) {
  const [open, setOpen] = useState(true);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent dismissible={!locked} mobilePresentation={centered ? "center" : "sheet"}>
        <DialogHeader>
          <DialogTitle>New project</DialogTitle>
          <button type="button">Help</button>
        </DialogHeader>
        <input aria-label="Project" defaultValue="Keep my draft" />
        <p>Body</p>
      </DialogContent>
    </Dialog>
  );
}

function point(y: number, x = 20) {
  return { pointerType: "touch", pointerId: 7, isPrimary: true, clientX: x, clientY: y };
}

function pull(target: Element, y = 180, x = 20) {
  fireEvent.pointerDown(target, point(10));
  fireEvent.pointerMove(target, point(y, x));
  fireEvent.pointerUp(target, point(y, x));
}

describe("phone sheet gestures", () => {
  beforeEach(() => {
    haptic.mockClear();
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(400);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    document.documentElement.removeAttribute("data-motion");
  });

  it("follows the title, softens the backdrop, then closes the dialog once", async () => {
    render(<Form />);
    const panel = screen.getByRole("dialog");
    const title = screen.getByText("New project");
    fireEvent.pointerDown(title, point(10));
    fireEvent.pointerMove(title, point(88));
    expect(panel).toHaveAttribute("data-sheet-pulling");
    expect(parseFloat(panel.style.getPropertyValue("--sheet-offset"))).toBeGreaterThan(60);
    expect(panel.previousElementSibling).toHaveAttribute("data-sheet-pulling");
    fireEvent.pointerMove(title, point(190));
    fireEvent.pointerMove(title, point(210));
    fireEvent.pointerUp(title, point(210));
    await waitFor(() => expect(panel).not.toBeInTheDocument());
    expect(haptic).toHaveBeenCalledExactlyOnceWith("selection");
  });

  it("returns from a short drag, cancellation or reversal with the input intact", () => {
    render(<Form />);
    const panel = screen.getByRole("dialog");
    const title = screen.getByText("New project");
    pull(title, 29);
    fireEvent.pointerDown(title, point(10));
    fireEvent.pointerMove(title, point(200));
    fireEvent.pointerCancel(title, point(200));
    fireEvent.pointerDown(title, point(10));
    fireEvent.pointerMove(title, point(220));
    fireEvent.pointerMove(title, point(20));
    fireEvent.pointerUp(title, point(20));
    expect(panel).not.toHaveAttribute("data-sheet-pulling");
    expect(panel.style.getPropertyValue("--sheet-offset")).toBe("");
    expect(screen.getByRole("textbox")).toHaveValue("Keep my draft");
  });

  it("only dismisses a short flick while it still has downward momentum", () => {
    render(<Form />);
    const title = screen.getByText("New project");
    const flick = (delay: number) => {
      for (const [event, timeStamp] of [
        [createEvent.pointerDown(title, point(10)), 0],
        [createEvent.pointerMove(title, point(50)), 40],
        [createEvent.pointerUp(title, point(50)), 40 + delay],
      ] as const) {
        Object.defineProperty(event, "timeStamp", { value: timeStamp });
        fireEvent(title, event);
      }
    };
    flick(120);
    expect(screen.getByRole("textbox")).toHaveValue("Keep my draft");
    expect(haptic).not.toHaveBeenCalled();
    flick(10);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(haptic).toHaveBeenCalledExactlyOnceWith("selection");
  });

  it("keeps a guarded sheet in place when its owner declines the close", async () => {
    const change = vi.fn();
    render(
      <Dialog open onOpenChange={change}>
        <DialogContent>
          <DialogTitle>Unsaved</DialogTitle>
        </DialogContent>
      </Dialog>,
    );
    const panel = screen.getByRole("dialog");
    const title = screen.getByText("Unsaved");
    fireEvent.pointerDown(title, { ...point(10), pointerType: "mouse" });
    fireEvent.pointerMove(title, point(210));
    fireEvent.pointerUp(title, point(210));
    expect(change).not.toHaveBeenCalled();
    pull(title);
    expect(change).toHaveBeenCalledExactlyOnceWith(false);
    await waitFor(() => expect(panel.style.getPropertyValue("--sheet-offset")).toBe(""));
    expect(panel).toBeVisible();
  });

  it("leaves scrolling, taps on controls, horizontal movement and multi-touch alone", () => {
    render(<Form />);
    const title = screen.getByText("New project");
    pull(screen.getByRole("textbox"));
    pull(screen.getByText("Help"));
    pull(screen.getByText("Body"));
    pull(title, 80, 200);
    fireEvent.pointerDown(title, point(10));
    fireEvent.pointerMove(title, point(54));
    fireEvent.pointerDown(title, { ...point(80), pointerId: 8, isPrimary: false });
    fireEvent.pointerMove(title, point(200));
    fireEvent.pointerUp(title, point(200));
    expect(screen.getByRole("dialog")).not.toHaveAttribute("data-sheet-pulling");
    expect(haptic).not.toHaveBeenCalled();
  });

  it("cannot dismiss a centered, locked or guided dialog", () => {
    const view = render(<Form centered />);
    const title = screen.getByText("New project");
    pull(title);
    view.rerender(<Form locked />);
    pull(title);
    expect(document.querySelector("[data-sheet-grip]")).toBeNull();
    view.rerender(
      <>
        <Form />
        <div data-coach-card />
      </>,
    );
    pull(screen.getByText("New project"));
    expect(screen.getByRole("dialog")).toBeVisible();
    expect(haptic).not.toHaveBeenCalled();
  });

  it("dismisses a phone action menu without selecting anything", async () => {
    const remove = vi.fn();
    render(
      <DropdownMenu defaultOpen>
        <DropdownMenuContent data-phone-actions>
          <DropdownMenuItem onSelect={remove}>Delete</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>,
    );
    const menu = await screen.findByRole("menu");
    const handle = menu.querySelector("[data-sheet-grip]");
    if (!handle) throw new Error("Missing grip");
    pull(handle);
    await waitFor(() => expect(menu).not.toBeInTheDocument());
    expect(remove).not.toHaveBeenCalled();
  });

  it("handles both detail sheets and chat panels without taking the side drawer", () => {
    const change = vi.fn();
    const sheet = (side: "left" | "right" | "bottom") => (
      <Sheet open onOpenChange={change}>
        <SheetContent side={side}>
          <SheetHeader>
            <SheetTitle>Title</SheetTitle>
          </SheetHeader>
        </SheetContent>
      </Sheet>
    );
    const view = render(sheet("left"));
    pull(screen.getByText("Title"));
    expect(change).not.toHaveBeenCalled();
    view.rerender(sheet("right"));
    pull(screen.getByText("Title"));
    expect(change).toHaveBeenCalledExactlyOnceWith(false);
    view.rerender(sheet("bottom"));
    const grip = document.querySelector("[data-sheet-grip]");
    if (!grip) throw Error("Missing grip");
    document.documentElement.dataset.motion = "reduce";
    fireEvent.pointerDown(grip, point(5));
    fireEvent.pointerMove(grip, point(193));
    expect(screen.getByRole("dialog").style.getPropertyValue("--sheet-offset")).toBe("");
    fireEvent.pointerUp(grip, point(193));
    expect(change).toHaveBeenCalledTimes(2);
  });
});
