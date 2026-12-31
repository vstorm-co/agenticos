import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./tabs";

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement,
  ) {
    const offset =
      this.getAttribute("role") === "tab" ? (this.closest('[role="tablist"]')?.scrollLeft ?? 0) : 0;
    const left =
      (this.getAttribute("role") === "tab" && this.textContent === "Settings" ? 260 : 0) - offset;
    const width = this.getAttribute("role") === "tablist" ? 200 : 80;
    return new DOMRect(left, 100, width, 40);
  });
});

afterEach(() => vi.restoreAllMocks());

function Strip({ value }: { value: string }) {
  return (
    <Tabs value={value}>
      <TabsList>
        <TabsTrigger value="cases">Cases</TabsTrigger>
        <TabsTrigger value="settings">Settings</TabsTrigger>
      </TabsList>
    </Tabs>
  );
}

it("reveals a tab selected by a deep link without scrolling the page vertically", async () => {
  render(<Strip value="settings" />);
  const strip = screen.getByRole("tablist");
  await waitFor(() => expect(strip.scrollLeft).toBe(140));
  expect(strip.scrollTop).toBe(0);
});

it("reveals a controlled selection changed by browser navigation", async () => {
  const view = render(<Strip value="cases" />);
  const strip = screen.getByRole("tablist");
  expect(strip.scrollLeft).toBe(0);
  view.rerender(<Strip value="settings" />);
  await waitFor(() => expect(strip.scrollLeft).toBe(140));
});

it("brings an earlier tab back into view when navigating back", async () => {
  const view = render(<Strip value="settings" />);
  const strip = screen.getByRole("tablist");
  await waitFor(() => expect(strip.scrollLeft).toBe(140));
  view.rerender(<Strip value="cases" />);
  await waitFor(() => expect(strip.scrollLeft).toBe(0));
});

it("forwards an object ref while a strip has no selected tab", () => {
  const ref = createRef<HTMLDivElement>();
  render(
    <Tabs>
      <TabsList ref={ref} />
    </Tabs>,
  );
  expect(ref.current).toBe(screen.getByRole("tablist"));
});

it("forwards a callback ref and clears it when the strip unmounts", () => {
  const ref = vi.fn();
  const view = render(
    <Tabs>
      <TabsList ref={ref} />
    </Tabs>,
  );
  expect(ref).toHaveBeenCalledWith(screen.getByRole("tablist"));
  view.unmount();
  expect(ref).toHaveBeenLastCalledWith(null);
});

it("supports an asChild list whose child has no rendered element", () => {
  function HiddenList() {
    return null;
  }
  render(
    <Tabs>
      <TabsList asChild>
        <HiddenList />
      </TabsList>
    </Tabs>,
  );
  expect(screen.queryByRole("tablist")).toBeNull();
});

it("keeps a selected tab's label out of the scroll affordance fade", async () => {
  const view = render(<Strip value="cases" />);
  const list = screen.getByRole("tablist");
  list.style.scrollPaddingLeft = "32px";
  list.style.scrollPaddingRight = "32px";
  view.rerender(<Strip value="settings" />);
  await waitFor(() => expect(list.scrollLeft).toBe(172));
});

it("keeps its own selection when nobody controls it, and says what was picked", async () => {
  const picked = vi.fn();
  const ref = createRef<HTMLDivElement>();
  render(
    <Tabs ref={ref} defaultValue="one" onValueChange={picked}>
      <TabsList>
        <TabsTrigger value="one">One</TabsTrigger>
        <TabsTrigger value="two">Two</TabsTrigger>
      </TabsList>
      <TabsContent value="one">First</TabsContent>
      <TabsContent value="two">Second</TabsContent>
    </Tabs>,
  );
  expect(ref.current).toContainElement(screen.getByRole("tablist"));
  await userEvent.click(screen.getByRole("tab", { name: "Two" }));
  expect(screen.getByText("Second")).toBeVisible();
  expect(picked).toHaveBeenCalledExactlyOnceWith("two");
});

it("starts one crossfade for a press, though the press and its focus both ask", async () => {
  const start = vi.fn((update: () => void) => {
    void Promise.resolve().then(update);
    return {
      ready: Promise.resolve(),
      finished: Promise.resolve(),
      skipTransition: vi.fn(),
    };
  });
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  try {
    render(
      <main id="main">
        <Tabs defaultValue="one">
          <TabsList>
            <TabsTrigger value="one">One</TabsTrigger>
            <TabsTrigger value="two">Two</TabsTrigger>
          </TabsList>
          <TabsContent value="two">Second</TabsContent>
        </Tabs>
      </main>,
    );
    const tab = screen.getByRole("tab", { name: "Two" });
    fireEvent.mouseDown(tab, { button: 0 });
    fireEvent.focus(tab);
    expect(start).toHaveBeenCalledOnce();
    expect(await screen.findByText("Second")).toBeVisible();
  } finally {
    Reflect.deleteProperty(document, "startViewTransition");
  }
});

it("does not ask again for a tab when a dialog hands focus back to it", async () => {
  const onValueChange = vi.fn();
  render(
    <>
      <Tabs value="cases" onValueChange={onValueChange}>
        <TabsList>
          <TabsTrigger value="cases">Cases</TabsTrigger>
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>
      </Tabs>
      <button>Stay</button>
    </>,
  );
  const settings = screen.getByRole("tab", { name: "Settings" });
  screen.getByRole("button", { name: "Stay" }).focus();
  settings.focus();
  expect(onValueChange).not.toHaveBeenCalled();
  screen.getByRole("tab", { name: "Cases" }).focus();
  await userEvent.keyboard("{ArrowRight}");
  await waitFor(() => expect(onValueChange).toHaveBeenCalledWith("settings"));
});

it("reveals the selected tab again once a count that arrived later has widened it", async () => {
  const observed = new Map<Element, () => void>();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private readonly resized: () => void) {}
      observe(element: Element) {
        observed.set(element, this.resized);
      }
      unobserve() {}
      disconnect() {}
    },
  );
  render(<Strip value="settings" />);
  const strip = screen.getByRole("tablist");
  strip.scrollLeft = 0;

  observed.get(screen.getByRole("tab", { name: "Settings" }))?.();

  expect(strip.scrollLeft).toBe(140);
  vi.unstubAllGlobals();
});
