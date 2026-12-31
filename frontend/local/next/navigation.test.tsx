import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { messagesOf } from "../messages";
import Link from "./link";
import { watchHistory } from "./location";
import { usePathname, useSearchParams } from "./navigation";

const routes = vi.hoisted(() => ({ preloadPath: vi.fn() }));
vi.mock("../routes", () => routes);
vi.mock("next-intl/server", () => import("./intl-server"));

function Where() {
  return <output>{`${usePathname()}?${useSearchParams()}`}</output>;
}

beforeEach(() => {
  watchHistory();
  window.history.replaceState(null, "", "/chat");
  routes.preloadPath.mockReset().mockResolvedValue(true);
});

describe("a link in the local console", () => {
  it("changes the screen without leaving the page", async () => {
    render(
      <>
        <Where />
        <Link href={{ pathname: "/inbox", query: { tab: "all", empty: undefined } }}>Inbox</Link>
      </>,
    );
    fireEvent.click(screen.getByRole("link"));
    expect(await screen.findByText("/inbox?tab=all")).toBeInTheDocument();
  });

  it("keeps the last of two quick taps, whichever code arrives first", async () => {
    let slow: (held: boolean) => void = () => undefined;
    routes.preloadPath.mockImplementation((path: string) =>
      path === "/slow" ? new Promise((resolve) => (slow = resolve)) : Promise.resolve(true),
    );
    render(
      <>
        <Where />
        <Link href="/slow">Slow</Link>
        <Link href="/quick">Quick</Link>
      </>,
    );
    fireEvent.click(screen.getByText("Slow"));
    fireEvent.click(screen.getByText("Quick"));
    await screen.findByText("/quick?");
    await act(async () => slow(true));
    expect(screen.getByText("/quick?")).toBeInTheDocument();
  });

  it("has a language before the address names it", async () => {
    const before: unknown[] = [];
    const push = window.history.pushState.bind(window.history);
    const spy = vi.spyOn(window.history, "pushState").mockImplementation((...args) => {
      before.push(messagesOf("pl"));
      push(...args);
    });
    render(<Link href="/pl/chat">Polski</Link>);
    fireEvent.click(screen.getByRole("link"));
    await vi.waitFor(() => expect(before).toHaveLength(1));
    expect(before[0]).toBeDefined();
    spy.mockRestore();
  });

  it("leaves a modified click to the browser", () => {
    render(<Link href="/inbox">Inbox</Link>);
    expect(fireEvent.click(screen.getByRole("link"), { metaKey: true })).toBe(true);
    expect(window.location.pathname).toBe("/chat");
  });
});

it("follows an address the console writes itself", async () => {
  render(<Where />);
  await act(async () => window.history.replaceState(null, "", "/chat?id=1"));
  expect(screen.getByText("/chat?id=1")).toBeInTheDocument();
});
