import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import Link from "next/link";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MainViewport } from "./main-viewport";

let path = "/en/chat";
vi.mock("next/navigation", () => ({ usePathname: () => path }));

describe("phone list return", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  });

  const list = (
    <MainViewport>
      <Link
        data-slot="phone-resource-row"
        href="/pl/agents/7"
        onClick={(event) => event.preventDefault()}
      >
        <span>Research</span>
      </Link>
    </MainViewport>
  );
  function visit(phone = true, metaKey = false) {
    vi.stubGlobal("matchMedia", () => ({ matches: phone }));
    path = "/pl/agents";
    const view = render(list);
    screen.getByRole("main").scrollBy = vi.fn();
    vi.spyOn(screen.getByRole("link"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 330, 300, 70),
    );
    fireEvent.click(screen.getByText("Research"), { metaKey });
    path = "/pl/agents/7";
    view.rerender(<MainViewport>Detail</MainViewport>);
    return view;
  }
  function showRows(view: ReturnType<typeof render>) {
    path = "/pl/agents";
    view.rerender(list);
    const link = screen.getByRole("link");
    const bounds = new DOMRect(0, 1230, 300, 70);
    vi.spyOn(link, "getBoundingClientRect").mockReturnValue(bounds);
    Object.defineProperty(link, "getClientRects", { value: () => [bounds] });
    return link;
  }

  it("restores the selected row even after the list loads and changes order", async () => {
    const view = visit();
    path = "/pl/agents";
    view.rerender(<MainViewport>Loading</MainViewport>);
    const row = showRows(view);
    await waitFor(() => expect(row).toHaveFocus());
    expect(screen.getByRole("main").scrollBy).toHaveBeenCalledExactlyOnceWith({
      top: 900,
      behavior: "instant",
    });
    expect(row).toHaveAttribute("data-resumed");
  });

  it("waits for the visible row and restores its own scrolling list", async () => {
    const view = visit();
    path = "/pl/agents";
    view.rerender(<MainViewport>Loading</MainViewport>);
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    view.rerender(
      <MainViewport>
        <div style={{ overflowY: "auto" }}>
          <div>
            <Link data-slot="phone-resource-row" href="/pl/agents/7">
              Research
            </Link>
          </div>
        </div>
      </MainViewport>,
    );
    const link = screen.getByRole("link");
    const scroller = screen.getByRole("main").firstElementChild;
    if (!(scroller instanceof HTMLElement)) throw new Error("Missing row scroller");
    Object.defineProperties(scroller, {
      scrollHeight: { value: 1200 },
      clientHeight: { value: 600 },
    });
    scroller.scrollBy = vi.fn();
    const bounds = new DOMRect(0, 130, 300, 70);
    vi.spyOn(link, "getBoundingClientRect").mockReturnValue(bounds);
    Object.defineProperty(link, "getClientRects", { value: () => [bounds] });
    await waitFor(() => expect(link).toHaveFocus());
    expect(scroller.scrollBy).toHaveBeenCalledExactlyOnceWith({ top: -200, behavior: "instant" });
    expect(screen.getByRole("main").scrollBy).not.toHaveBeenCalled();
  });

  it.each([
    "desktop",
    "another page",
    "changed search",
    "manual scroll",
    "modified click",
    "editing",
  ])("does not move the page after %s", async (reason) => {
    const view = visit(reason !== "desktop", reason === "modified click");
    if (reason === "changed search") window.history.replaceState(null, "", "?q=new");
    path = reason === "another page" ? "/pl/projects" : "/pl/agents";
    view.rerender(
      <MainViewport>
        <input aria-label="Filter" />
      </MainViewport>,
    );
    if (reason === "manual scroll") fireEvent.pointerDown(screen.getByRole("main"));
    if (reason === "editing") {
      screen.getByRole("textbox").focus();
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    }
    const row = showRows(view);
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    expect(row).not.toHaveFocus();
    expect(screen.getByRole("main").scrollBy).not.toHaveBeenCalled();
  });
});

it("omits the empty native strip and page padding for chat in every locale", () => {
  const view = render(<MainViewport>Chat</MainViewport>);
  for (const route of ["/en/chat", "/pl/chat", "/de/chat", "/chat"]) {
    path = route;
    view.rerender(<MainViewport>Chat</MainViewport>);
    expect(view.container.querySelector(".window-drag-strip")).toBeNull();
    expect(view.container.querySelector(".chat-window-drag-region")).toHaveAttribute(
      "data-tauri-drag-region",
    );
    expect(screen.getByRole("main")).toHaveClass("p-0");
    expect(screen.getByRole("main")).not.toHaveClass("pt-(--page-inset-top)");
  }
});

it("restores the ordinary page frame when leaving chat", () => {
  path = "/en/chat";
  const view = render(<MainViewport>Page</MainViewport>);
  for (const route of ["/en/agents", "/en/chatty"]) {
    path = route;
    view.rerender(<MainViewport>Page</MainViewport>);
    expect(view.container.querySelector(".window-drag-strip")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveClass("pt-(--page-inset-top)");
    expect(view.container.querySelector(".chat-window-drag-region")).toBeNull();
    expect(screen.getByRole("main")).not.toHaveClass("p-0");
  }
});
