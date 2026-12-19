import Link from "next/link";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { takeOwnTraversal, traverseHistory } from "@/lib/history-entries";
import { useUnsavedChangesStore, type UnsavedSource } from "@/stores/unsaved-changes-store";
import { UnsavedChangesGuard } from "./unsaved-changes-guard";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

function hold(id = "editor", source: Partial<UnsavedSource> = {}) {
  const held = { discard: vi.fn(), ...source };
  act(() => useUnsavedChangesStore.getState().register(id, held));
  return held;
}

function page(...links: { href: string; label: string; target?: string; download?: boolean }[]) {
  render(
    <>
      {links.map(({ href, label, target, download }) => (
        <a key={label} href={href} target={target} download={download}>
          {label}
        </a>
      ))}
      <UnsavedChangesGuard />
    </>,
  );
}

const asked = () => screen.queryByRole("dialog", { name: "You have unsaved changes" });

beforeEach(() => {
  takeOwnTraversal();
  useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
  window.history.replaceState(null, "", "/datasets/ds-1");
});
afterEach(() => vi.clearAllMocks());

describe("UnsavedChangesGuard", () => {
  it("has the browser ask before the tab closes, only while something is held", () => {
    page();
    const free = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(free);
    expect(free.defaultPrevented).toBe(false);

    hold();
    const held = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(held);
    expect(held.defaultPrevented).toBe(true);
  });

  it("asks before a link leaves, and goes there in place of its own entry once discarded", async () => {
    page({ href: "/agents?tab=all#top", label: "Agents" });
    const editor = hold();
    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    expect(asked()).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(editor.discard).toHaveBeenCalled();
    expect(router.replace).toHaveBeenCalledWith("/agents?tab=all#top");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("pushes the link's page when its own entry was already replaced", async () => {
    page({ href: "/agents", label: "Agents" });
    hold();
    window.history.replaceState({}, "", "/datasets/ds-1?tab=grading");
    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(router.push).toHaveBeenCalledWith("/agents");
  });

  it("stays on the page when asked to, with Escape as much as with the button", async () => {
    page({ href: "/agents", label: "Agents" });
    hold();
    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    await userEvent.click(screen.getByRole("button", { name: "Stay" }));
    expect(asked()).toBeNull();

    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    await userEvent.keyboard("{Escape}");
    expect(asked()).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("offers Save only where every held change can be saved, and says so while saving", async () => {
    let finish: (saved: boolean) => void = () => {};
    page({ href: "/agents", label: "Agents" });
    hold("grading", { save: () => new Promise<boolean>((resolve) => (finish = resolve)) });
    hold("editor");
    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByText(/Stay to finish them, or discard them/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stay" }));

    act(() => useUnsavedChangesStore.getState().unregister("editor"));
    await userEvent.click(screen.getByRole("link", { name: "Agents" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    // Escape while saving leaves the question where it is.
    await userEvent.keyboard("{Escape}");
    expect(asked()).toBeInTheDocument();
    await act(async () => finish(true));
    expect(router.replace).toHaveBeenCalledWith("/agents");
  });

  it("lets through what is not leaving this app's page", async () => {
    page(
      { href: "https://example.com/docs", label: "Elsewhere" },
      { href: "/report.csv", label: "File", download: true },
      { href: "/agents", label: "New tab", target: "_blank" },
      { href: "/datasets/ds-1#cases", label: "Here" },
      { href: "/agents", label: "Agents" },
    );
    hold();
    for (const name of ["Elsewhere", "File", "New tab", "Here"]) {
      fireEvent.click(screen.getByRole("link", { name }));
      expect(asked()).toBeNull();
    }
    fireEvent.click(screen.getByRole("link", { name: "Agents" }), { metaKey: true });
    fireEvent.click(screen.getByRole("link", { name: "Agents" }), { button: 1 });
    const handled = new MouseEvent("click", { bubbles: true, cancelable: true });
    handled.preventDefault();
    screen.getByRole("link", { name: "Agents" }).dispatchEvent(handled);
    fireEvent.click(document.body);
    expect(asked()).toBeNull();
  });

  it("keeps local section drafts while guarding links that leave the page", () => {
    window.history.replaceState(null, "", "/pl/orgs/acme/members");
    const activate = vi.fn();
    render(
      <>
        <Link
          href="/orgs/acme/members?tab=assistant"
          data-preserve-drafts=""
          onClick={(event) => {
            event.preventDefault();
            activate();
          }}
        >
          Services
        </Link>
        <Link href="/orgs/acme/roles" data-preserve-drafts="">
          Roles
        </Link>
        <UnsavedChangesGuard />
      </>,
    );
    const editor = hold();
    fireEvent.click(screen.getByRole("link", { name: "Services" }));
    expect(activate).toHaveBeenCalledOnce();
    expect(asked()).toBeNull();
    expect(editor.discard).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("link", { name: "Roles" }));
    expect(asked()).toBeInTheDocument();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("does not hold links once nothing is unsaved", () => {
    page({ href: "/agents", label: "Agents" });
    fireEvent.click(screen.getByRole("link", { name: "Agents" }));
    expect(asked()).toBeNull();
  });

  it("asks before Back leaves, and goes back past its own entry once discarded", async () => {
    const go = vi.spyOn(window.history, "go").mockImplementation(() => {});
    page();
    const length = window.history.length;
    hold();
    expect(window.history.length).toBe(length + 1);
    expect((window.history.state as Record<string, unknown>).__unsavedHeld).toBe(true);

    // Forward onto the held entry is not leaving.
    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate", { state: { __unsavedHeld: true } }));
    });
    expect(asked()).toBeNull();

    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    });
    expect(asked()).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(go).toHaveBeenCalledWith(-2);
  });

  it("pushes no second entry for a page that already has one", () => {
    window.history.replaceState({ __unsavedHeld: true }, "", "/datasets/ds-1");
    page();
    const length = window.history.length;
    hold();
    expect(window.history.length).toBe(length);
  });

  it("lets a step back the app takes itself through without asking", () => {
    const go = vi.spyOn(window.history, "go").mockImplementation(() => {});
    page();
    hold();
    traverseHistory(-2);
    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    });
    expect(asked()).toBeNull();
    expect(go).toHaveBeenCalledTimes(1);
  });

  it("steps Back over an entry left behind once nothing is held", () => {
    const go = vi.spyOn(window.history, "go").mockImplementation(() => {});
    page();
    hold();
    act(() => useUnsavedChangesStore.getState().unregister("editor"));
    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate", { state: { __unsavedHeld: true } }));
    });
    expect(go).toHaveBeenCalledWith(-1);

    go.mockClear();
    act(() => {
      // That step lands, and then Back onto an ordinary entry is left alone.
      window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
      window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    });
    expect(go).not.toHaveBeenCalled();
  });

  it("steps Forward over it when Forward is what landed there", () => {
    const go = vi.spyOn(window.history, "go").mockImplementation(() => {});
    const navigation = Object.assign(new EventTarget(), { currentEntry: { index: 3 } });
    Object.defineProperty(window, "navigation", { value: navigation, configurable: true });
    try {
      page();
      act(() => {
        navigation.dispatchEvent(
          Object.assign(new Event("currententrychange"), { from: { index: 2 } }),
        );
        window.dispatchEvent(new PopStateEvent("popstate", { state: { __unsavedHeld: true } }));
      });
      expect(go).toHaveBeenCalledWith(1);
    } finally {
      Reflect.deleteProperty(window, "navigation");
    }
  });
});
