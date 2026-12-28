import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { useState } from "react";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
} from "./dropdown-menu";

function menu(select = vi.fn()) {
  render(
    <DropdownMenu>
      <DropdownMenuTrigger>Options</DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem onSelect={select}>Duplicate</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>,
  );
  return screen.getByRole("button", { name: "Options" });
}
function touch(target: Element, type: "pointerdown" | "pointerup", x = 20) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperties(event, {
    pointerType: { value: "touch" },
    isPrimary: { value: true },
    pointerId: { value: 7 },
    clientX: { value: x },
    clientY: { value: 30 },
    button: { value: 0 },
    ctrlKey: { value: false },
  });
  fireEvent(target, event);
}
it("opens after touch release, so the opening gesture cannot select a menu item", async () => {
  const select = vi.fn();
  const trigger = menu(select);
  touch(trigger, "pointerdown");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  touch(trigger, "pointerup");
  fireEvent.click(trigger);
  expect(await screen.findByRole("menu")).toBeInTheDocument();
  expect(select).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("menuitem", { name: "Duplicate" }));
  expect(select).toHaveBeenCalledTimes(1);
});
it("opens once on a WebKit tap without a compatibility click", async () => {
  const select = vi.fn();
  const trigger = menu(select);
  touch(trigger, "pointerdown");
  touch(trigger, "pointerup");
  expect(await screen.findByRole("menu")).toBeVisible();
  expect(select).not.toHaveBeenCalled();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).toBeNull();
});

it("ignores a drag even when the browser later sends a click", () => {
  const trigger = menu();
  touch(trigger, "pointerdown");
  touch(trigger, "pointerup", 70);
  fireEvent.click(trigger);
  expect(screen.queryByRole("menu")).toBeNull();
});

it("does not repeat a native click or override a caller that cancels it", async () => {
  const block = vi.fn((event: React.MouseEvent<HTMLButtonElement>) => event.preventDefault());
  render(
    <DropdownMenu>
      <DropdownMenuTrigger onClick={block}>Options</DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem>Item</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>,
  );
  const trigger = screen.getByRole("button", { name: "Options" });
  touch(trigger, "pointerdown");
  touch(trigger, "pointerup");
  fireEvent.click(trigger);
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  expect(block).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("menu")).toBeNull();
});

it("retains mouse, keyboard and Escape behavior", async () => {
  const trigger = menu();
  await userEvent.click(trigger);
  expect(screen.getByRole("menu")).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  trigger.focus();
  await userEvent.keyboard("{Enter}");
  expect(screen.getByRole("menu")).toBeInTheDocument();
});
it("does not open after a cancelled gesture", () => {
  const trigger = menu();
  touch(trigger, "pointerdown");
  fireEvent.pointerCancel(trigger);
  fireEvent.click(trigger);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
});
it("preserves controlled and initially-open menus", async () => {
  function Controlled() {
    const [open, setOpen] = useState(true);
    return (
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger>Controlled</DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem>Item</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    );
  }
  render(<Controlled />);
  expect(screen.getByRole("menu")).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
});

it("preserves default-open state and caller cancellation of touch opening", async () => {
  const view = render(
    <DropdownMenu defaultOpen>
      <DropdownMenuTrigger>Default</DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem>Item</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>,
  );
  expect(screen.getByRole("menu")).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  view.unmount();
  render(
    <DropdownMenu>
      <DropdownMenuTrigger onPointerDown={(event) => event.preventDefault()}>
        Blocked
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem>Item</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>,
  );
  const trigger = screen.getByRole("button", { name: "Blocked" });
  touch(trigger, "pointerdown");
  fireEvent.click(trigger);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
});
