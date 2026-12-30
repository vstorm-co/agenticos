import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrowserPanelAutoOpen, LiveBrowsesProvider, TurnBrowses } from "./browser-card";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceTabs } from "./chat-workspace-tabs";
import { ChatScope } from "@/stores/chat-scope";
import type { ToolCall } from "@/types";
import type { Browse } from "@/lib/browse";
import { useAuthStore } from "@/stores";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";

const live = vi.hoisted(() => ({
  value: {
    browse: null as Browse | null,
    task: "",
    canControl: false,
    canRemember: false,
    status: "connecting" as string,
    send: vi.fn(),
  },
  calls: [] as [string, string, boolean | undefined][],
}));

vi.mock("@/hooks/use-live-browse", () => ({
  useLiveBrowse: (runId: string, callId: string, enabled?: boolean) => {
    live.calls.push([runId, callId, enabled]);
    return live.value;
  },
}));

function browse(overrides: Partial<Browse> = {}): Browse {
  return {
    callId: "c1",
    runId: "run-1",
    goal: "find the price",
    maxSteps: 25,
    url: "https://example.test/pricing",
    title: "Pricing",
    steps: [],
    image: null,
    imageStep: -1,
    outcome: null,
    detail: null,
    ...overrides,
  };
}

function call(id = "c1", args: Record<string, unknown> = {}): ToolCall {
  return { id, name: "browse_web", args, status: "completed" };
}

/** The turn's `browse_web` calls, drawn against the browses live in the chat. */
function BrowserCards({ browses, calls }: { browses: Browse[]; calls?: ToolCall[] }) {
  return (
    <LiveBrowsesProvider value={{ browses }}>
      <TurnBrowses calls={calls ?? browses.map((entry) => call(entry.callId))} />
    </LiveBrowsesProvider>
  );
}

beforeEach(() => {
  live.value = {
    browse: null,
    task: "",
    canControl: false,
    canRemember: false,
    status: "connecting",
    send: vi.fn(),
  };
  live.calls = [];
  useAuthStore.setState({ user: { id: "u1", full_name: "Ada", email: "ada@acme.test" } as never });
  useBrowserPanelStore.setState({ openCallId: null });
});

function WorkspaceBrowsers({ navigable }: { navigable: boolean }) {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={() => workspace.openPanel("files")}>Show files</button>
      <output aria-label="Active workspace">{workspace.activePanel}</output>
      <BrowserCards browses={[browse({ navigable })]} />
    </>
  );
}

function BrowserSelection({ browses }: { browses: Browse[] }) {
  const workspace = useRequiredChatWorkspace();
  const open = useBrowserPanelStore((state) => state.open);
  const selected = useBrowserPanelStore((state) => state.openCallId);
  return (
    <>
      <button onClick={() => open("old")}>Select old browser</button>
      <button onClick={() => workspace.openPanel("files")}>Show files</button>
      <output aria-label="Selected browser">{selected}</output>
      <output aria-label="Active workspace">{workspace.activePanel}</output>
      <ChatWorkspaceTabs panel="files" />
      <BrowserPanelAutoOpen browses={browses} />
    </>
  );
}

it.each([false, true])(
  "clears the old browser and allows new auto-open (scoped: %s)",
  async (scoped) => {
    const user = userEvent.setup();
    if (scoped) useBrowserPanelStore.getState().open("main-chat");
    const content = (id: string, browses: Browse[] = []) => {
      const workspace = (
        <ChatWorkspaceProvider shared conversationId={id}>
          <BrowserSelection browses={browses} />
        </ChatWorkspaceProvider>
      );
      return scoped ? <ChatScope agentId="assistant">{workspace}</ChatScope> : workspace;
    };
    const view = render(content("a"));
    await user.click(screen.getByRole("button", { name: "Select old browser" }));
    view.rerender(content("b"));
    expect(screen.getByLabelText("Selected browser")).toBeEmptyDOMElement();
    await user.click(screen.getByRole("button", { name: "Show files" }));
    expect(screen.queryByRole("tab", { name: "Browser" })).not.toBeInTheDocument();
    view.rerender(content("b", [browse({ callId: "new", runId: "run-b", navigable: true })]));
    expect(screen.getByLabelText("Selected browser")).toHaveTextContent("new");
    expect(screen.getByLabelText("Active workspace")).toHaveTextContent("files");
    await user.click(screen.getByRole("tab", { name: "Browser" }));
    expect(screen.getByLabelText("Active workspace")).toHaveTextContent("browser");
    if (scoped) expect(useBrowserPanelStore.getState().openCallId).toBe("main-chat");
  },
);

it("opens the new conversation's running browser in the same update that changes conversation", async () => {
  const content = (id: string, browses: Browse[]) => (
    <ChatWorkspaceProvider shared conversationId={id}>
      <BrowserSelection browses={browses} />
    </ChatWorkspaceProvider>
  );
  const view = render(content("a", []));
  await userEvent.click(screen.getByRole("button", { name: "Select old browser" }));
  view.rerender(content("b", [browse({ callId: "new", runId: "run-b", navigable: true })]));
  expect(screen.getByLabelText("Selected browser")).toHaveTextContent("new");
  expect(screen.getByLabelText("Active workspace")).toHaveTextContent("browser");
});

it("retains the draft browser when the conversation receives its first id", async () => {
  const content = (id: string | null) => (
    <ChatWorkspaceProvider shared conversationId={id}>
      <BrowserSelection browses={[]} />
    </ChatWorkspaceProvider>
  );
  const view = render(content(null));
  await userEvent.click(screen.getByRole("button", { name: "Select old browser" }));
  view.rerender(content("saved"));
  expect(screen.getByLabelText("Selected browser")).toHaveTextContent("old");
  expect(screen.getByLabelText("Active workspace")).toHaveTextContent("browser");
});

it.each([true, false])(
  "reopens the retained browser from Files and toggles it closed (navigable: %s)",
  async (navigable) => {
    const user = userEvent.setup();
    render(
      <ChatWorkspaceProvider shared>
        <WorkspaceBrowsers navigable={navigable} />
      </ChatWorkspaceProvider>,
    );
    const open = async () => {
      if (navigable) await user.click(screen.getByRole("button", { name: "Pricing" }));
      else {
        await user.click(screen.getByRole("button", { name: "Browser options" }));
        await user.click(screen.getByRole("menuitem", { name: "Open beside the chat" }));
      }
    };
    await open();
    expect(screen.getByLabelText("Active workspace")).toHaveTextContent("browser");
    await user.click(screen.getByRole("button", { name: "Show files" }));
    expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
    expect(screen.getByLabelText("Active workspace")).toHaveTextContent("files");
    if (navigable)
      expect(screen.getByRole("button", { name: "Pricing" })).toHaveAttribute(
        "aria-expanded",
        "false",
      );
    await open();
    expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
    expect(screen.getByLabelText("Active workspace")).toHaveTextContent("browser");
    await user.click(
      screen.getByRole("button", {
        name: navigable ? "Pricing" : /example.test is open in the browser panel/,
      }),
    );
    expect(useBrowserPanelStore.getState().openCallId).toBeNull();
    expect(screen.getByLabelText("Active workspace")).toBeEmptyDOMElement();
  },
);

describe("TurnBrowses - a browse as a browser under its message", () => {
  it("draws nothing for a turn that did not browse", () => {
    const { container } = render(<BrowserCards browses={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("draws a running browse as a browser, live, with the way to take over", async () => {
    live.value = {
      ...live.value,
      browse: browse({ title: "Live copy" }),
      canControl: true,
      status: "live",
    };
    render(<BrowserCards browses={[browse()]} />);

    expect(live.calls.at(-1)).toEqual(["run-1", "c1", true]);
    expect(screen.getByRole("heading", { name: "Live copy" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Take over/ }));
    expect(live.value.send).toHaveBeenCalledWith({ type: "take_over" });
  });

  it("sets several side by side, each its own browser", () => {
    const { container } = render(
      <BrowserCards
        browses={[browse({ tabId: "one" }), browse({ callId: "c2", tabId: "two", title: "Docs" })]}
      />,
    );

    expect(screen.getByRole("heading", { name: "Pricing" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Docs" })).toBeInTheDocument();
    expect(container.querySelector(".md\\:grid-cols-2")).not.toBeNull();
  });

  it("opens beside the chat, and lets its inline socket go", async () => {
    render(<BrowserCards browses={[browse()]} />);

    await userEvent.click(screen.getByRole("button", { name: "Browser options" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Open beside the chat" }));

    expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
    expect(live.calls.at(-1)).toEqual(["run-1", "c1", false]);
    await userEvent.click(
      screen.getByRole("button", { name: /example.test is open in the browser panel/ }),
    );
    expect(useBrowserPanelStore.getState().openCallId).toBeNull();
    expect(live.calls.at(-1)).toEqual(["run-1", "c1", true]);
  });

  it("fetches a finished browse's cached last view", () => {
    render(<BrowserCards browses={[browse({ outcome: "done" })]} />);
    expect(live.calls.at(-1)).toEqual(["run-1", "c1", true]);
    expect(screen.getByRole("heading", { name: "Pricing" })).toBeInTheDocument();
  });

  it("keeps a browse from an earlier turn, with the way to the site", () => {
    // Nothing live in this chat for it any more - the line used to vanish with
    // the next message.
    render(
      <BrowserCards
        browses={[]}
        calls={[call("old", { start_url: "https://vstorm.co/pricing" })]}
      />,
    );

    expect(screen.getByText("Browsed vstorm.co")).toBeVisible();
    expect(screen.getByRole("link", { name: /Visit site/ })).toHaveAttribute(
      "href",
      "https://vstorm.co/pricing",
    );
  });

  it("names the site a browser_open went to, from its url", () => {
    const opened: ToolCall = {
      id: "open",
      name: "browser_open",
      args: { url: "https://www.bing.com/news/search?q=Poland" },
      status: "completed",
    };
    render(<BrowserCards browses={[]} calls={[opened]} />);

    expect(screen.getByText("Browsed bing.com")).toBeVisible();
  });

  it("says the agent browsed the web when the call named no page", () => {
    render(<BrowserCards browses={[]} calls={[call("old")]} />);

    expect(screen.getByText("Browsed the web")).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("says once that the agent used a computer, however many runs did", () => {
    const desktop = (id: string, name: string): ToolCall => ({
      id,
      name,
      args: {},
      status: "completed",
    });
    render(
      <BrowserCards
        browses={[]}
        calls={[desktop("look", "computer_screenshot"), desktop("act", "computer_act")]}
      />,
    );

    expect(screen.getAllByText("Used a computer")).toHaveLength(1);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("draws a desktop's window and no line beside it", () => {
    const calls: ToolCall[] = [
      { id: "look", name: "computer_screenshot", args: {}, status: "completed" },
      { id: "act", name: "computer_act", args: {}, status: "completed" },
    ];
    render(<BrowserCards browses={[browse({ callId: "act", url: null })]} calls={calls} />);

    expect(screen.queryByText("Used a computer")).toBeNull();
  });
});

it("opens the native tab panel rather than presenting an empty screenshot", async () => {
  const user = userEvent.setup();
  render(<BrowserCards browses={[browse({ nativeId: "native-browser-test", outcome: "done" })]} />);
  await user.click(screen.getByRole("button", { name: "Pricing" }));
  expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
  expect(screen.getByRole("button", { name: "Pricing" })).toHaveAttribute("aria-expanded", "true");
  await user.click(screen.getByRole("button", { name: "Pricing" }));
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
  await user.keyboard("{Enter}");
  expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
});

it("opens a new native browse automatically in the desktop console", () => {
  window.__AGENTICOS_SHELL__ = {
    platform: "macos",
    version: "0.2.0",
    window: "main",
    vibrancy: true,
  };
  try {
    render(<BrowserPanelAutoOpen browses={[browse({ nativeId: "native-browser-test" })]} />);
    expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
  } finally {
    delete window.__AGENTICOS_SHELL__;
  }
});

it("automatically opens a remote browser without rendering a second preview", () => {
  const { container } = render(<BrowserPanelAutoOpen browses={[browse({ navigable: true })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
  expect(container).toBeEmptyDOMElement();
});

it("respects closing throughout a run and opens again for a new run", () => {
  const { rerender } = render(<BrowserPanelAutoOpen browses={[browse({ navigable: true })]} />);
  act(() => useBrowserPanelStore.getState().close());
  rerender(<BrowserPanelAutoOpen browses={[browse({ callId: "next", navigable: true })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
  rerender(
    <BrowserPanelAutoOpen browses={[browse({ callId: "new", runId: "run-2", navigable: true })]} />,
  );
  expect(useBrowserPanelStore.getState().openCallId).toBe("new");
});

it("does not change the selected page when another browser session starts", () => {
  useBrowserPanelStore.getState().open("reading");
  render(<BrowserPanelAutoOpen browses={[browse({ navigable: true })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBe("reading");
});

it("does not automatically reopen a completed browser", () => {
  render(<BrowserPanelAutoOpen browses={[browse({ navigable: true, outcome: "done" })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
});

it("does not automatically open a native browser outside the desktop shell", () => {
  render(<BrowserPanelAutoOpen browses={[browse({ nativeId: "native" })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
});

it("ignores an empty conversation and opens browser entries without run ids", () => {
  const { container, rerender } = render(<BrowserPanelAutoOpen browses={[]} />);
  expect(container).toBeEmptyDOMElement();
  rerender(<BrowserPanelAutoOpen browses={[browse({ runId: undefined, navigable: true })]} />);
  expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
});

it("keeps legacy previews without a run or host readable in the panel", () => {
  const entry = browse({ runId: null, url: null, title: null });
  const { rerender } = render(<BrowserCards browses={[entry]} />);
  expect(live.calls.at(-1)).toEqual(["", "c1", false]);
  act(() => useBrowserPanelStore.getState().open("c1"));
  rerender(<BrowserCards browses={[entry]} />);
  expect(
    screen.getByRole("button", { name: "Browser is open in the browser panel" }),
  ).toBeInTheDocument();
});

it("labels browser links with their host or the browser name when no title is available", () => {
  render(
    <BrowserCards
      browses={[
        browse({ navigable: true, tabId: "one", title: null }),
        browse({ callId: "c2", tabId: "two", navigable: true, title: null, url: null }),
      ]}
    />,
  );
  expect(screen.getByRole("button", { name: "Browsed example.test" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Browsed the web" })).toBeInTheDocument();
});

it("recovers a visited article's identity from its stored result when its arguments contain no URL", () => {
  render(
    <BrowserCards
      browses={[]}
      calls={[
        {
          ...call("article"),
          name: "browser_click",
          args: { element: 12 },
          result:
            "Done: clicked element 12.\n\nPAGE: Article about Poland - https://www.onet.pl/news/poland\nSCROLL: more below",
        },
      ]}
    />,
  );
  expect(screen.getByText("Article about Poland")).toBeVisible();
  expect(screen.getByText("onet.pl")).toBeVisible();
  expect(screen.getByRole("link", { name: /Visit site/ })).toHaveAttribute(
    "href",
    "https://www.onet.pl/news/poland",
  );
  expect(screen.queryByText("Browsed the web")).toBeNull();
});

it("updates one card as the same tab clicks, reads, scrolls and goes back", () => {
  const page = (id: string, name: string, title: string, url: string): ToolCall => ({
    id,
    name,
    args: {},
    status: "completed",
    result: `PAGE: ${title} - ${url}\nSCROLL: more below`,
  });
  render(
    <BrowserCards
      browses={[]}
      calls={[
        page("open", "browser_open", "Onet", "https://onet.pl/"),
        page("click", "browser_click", "Article", "https://onet.pl/article"),
        page("read", "browser_read", "Article", "https://onet.pl/article"),
        page("scroll", "browser_scroll", "Article", "https://onet.pl/article"),
        page("back", "browser_back", "Onet", "https://onet.pl/"),
      ]}
    />,
  );
  expect(screen.getAllByRole("link", { name: /Visit site/ })).toHaveLength(1);
  expect(screen.getByRole("link", { name: /Visit site/ })).toHaveAttribute(
    "href",
    "https://onet.pl/",
  );
});

it("does not add a historical card beside a live view when the same tab is read again", () => {
  render(
    <BrowserCards
      browses={[browse({ callId: "open", navigable: true, tabId: "main" })]}
      calls={[
        { ...call("open"), name: "browser_open" },
        {
          ...call("read"),
          name: "browser_read",
          result: "PAGE: Pricing - https://example.test/pricing",
        },
      ]}
    />,
  );
  expect(screen.getAllByRole("button", { name: "Pricing" })).toHaveLength(1);
  expect(screen.queryByRole("link", { name: /Visit site/ })).toBeNull();
});

it("switches browser cards without closing a different selected page", async () => {
  render(
    <BrowserCards
      browses={[
        browse({ navigable: true, tabId: "one" }),
        browse({ navigable: true, tabId: "two", callId: "c2", title: "Docs" }),
      ]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Pricing" }));
  await userEvent.click(screen.getByRole("button", { name: "Docs" }));
  expect(useBrowserPanelStore.getState().openCallId).toBe("c2");
  expect(screen.getByRole("button", { name: "Pricing" })).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByRole("button", { name: "Docs" })).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(screen.getByRole("button", { name: "Docs" }));
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
});

it("opens a local desktop beside the chat instead of an inline preview", async () => {
  const desktop = browse({
    navigable: false,
    localDesktop: true,
    title: "This computer",
  });
  render(
    <ChatWorkspaceProvider shared environmentPanels={["desktop"]}>
      <DesktopRouting />
      <BrowserCards browses={[desktop]} calls={[{ ...call(), name: "computer_screenshot" }]} />
    </ChatWorkspaceProvider>,
  );
  expect(live.calls).toEqual([]);
  expect(screen.queryByRole("application")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Used a computer" }));
  expect(screen.getByLabelText("Desktop routing")).toHaveTextContent("desktop:desktop");
});

it("keeps a run-scoped sandbox desktop inline when Workspace has a Desktop pane", () => {
  const desktop = browse({ navigable: false, title: "Sandbox desktop", url: null });
  render(
    <ChatWorkspaceProvider shared environmentPanels={["desktop"]}>
      <BrowserCards browses={[desktop]} calls={[{ ...call(), name: "computer_screenshot" }]} />
    </ChatWorkspaceProvider>,
  );
  expect(screen.getByRole("heading", { name: "Sandbox desktop" })).toBeInTheDocument();
  expect(live.calls).toContainEqual(["run-1", "c1", true]);
  expect(screen.queryByRole("button", { name: "Used a computer" })).not.toBeInTheDocument();
});

it("opens an owned desktop beside the chat without a second live socket inside the message", async () => {
  const desktop = browse({
    environmentId: "22222222-2222-4222-8222-222222222222",
    navigable: false,
  });
  render(
    <ChatWorkspaceProvider shared environmentPanels={["desktop"]}>
      <DesktopRouting />
      <BrowserCards browses={[desktop]} calls={[{ ...call(), name: "computer_screenshot" }]} />
    </ChatWorkspaceProvider>,
  );
  expect(live.calls).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Used a computer" }));
  expect(screen.getByLabelText("Desktop routing")).toHaveTextContent("desktop:desktop");
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
});
function DesktopRouting() {
  const workspace = useRequiredChatWorkspace();
  return (
    <output aria-label="Desktop routing">
      {workspace.activePanel}:{workspace.environment}
    </output>
  );
}

it("keeps compact page links together in a wrapping row", () => {
  const { container } = render(
    <BrowserCards
      browses={[
        browse({ navigable: true, tabId: "one", title: "One" }),
        browse({ callId: "two", navigable: true, tabId: "two", title: "Two" }),
      ]}
    />,
  );
  expect(screen.getByRole("button", { name: "One" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Two" })).toBeInTheDocument();
  expect(container.querySelector("[data-browser-visits]")).toHaveClass(
    "flex",
    "flex-wrap",
    "gap-2",
  );
  expect(container.querySelector("[data-browser-visits]")).not.toHaveClass("md:grid-cols-2");
});

it("opens a completed retained browser in its live workspace instead of a historical preview", async () => {
  useBrowserPanelStore.getState().open("old-history");
  const retained = browse({
    navigable: true,
    outcome: "done",
    environmentId: "22222222-2222-4222-8222-222222222222",
  });
  render(
    <ChatWorkspaceProvider shared environmentPanels={["browser"]}>
      <DesktopRouting />
      <BrowserCards browses={[retained]} />
    </ChatWorkspaceProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Pricing" }));
  expect(screen.getByLabelText("Desktop routing")).toHaveTextContent("browser:browser");
  expect(useBrowserPanelStore.getState().openCallId).toBe("old-history");
  expect(screen.getByRole("button", { name: "Pricing" })).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(screen.getByRole("button", { name: "Pricing" }));
  expect(screen.getByLabelText("Desktop routing")).toHaveTextContent(":browser");
});

it.each([false, true])(
  "keeps historical preview routing without an authorized Browser pane (native: %s)",
  async (native) => {
    const retained = browse({
      navigable: true,
      outcome: "done",
      environmentId: "22222222-2222-4222-8222-222222222222",
      nativeId: native ? "local-tab" : undefined,
    });
    render(
      <ChatWorkspaceProvider shared environmentPanels={native ? ["browser"] : ["desktop"]}>
        <DesktopRouting />
        <BrowserCards browses={[retained]} />
      </ChatWorkspaceProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Pricing" }));
    expect(screen.getByLabelText("Desktop routing")).toHaveTextContent("browser:");
    expect(screen.getByLabelText("Desktop routing")).not.toHaveTextContent("browser:browser");
    expect(useBrowserPanelStore.getState().openCallId).toBe("c1");
  },
);
