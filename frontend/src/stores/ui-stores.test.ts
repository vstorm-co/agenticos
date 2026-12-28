import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DEFAULT_COLLAPSED_BANDS,
  useChatBandsStore,
  useChatSidebarStore,
} from "./chat-sidebar-store";
import { useConversationStore } from "./conversation-store";
import { useFilePreviewStore } from "./file-preview-store";
import { useOrgStore } from "./org-store";
import { useSidebarStore } from "./sidebar-store";
import { createSourcesPanelStore, useSourcesPanelStore } from "./sources-panel-store";
import { createBrowserPanelStore } from "./browser-panel-store";
import { getResolvedTheme, useThemeStore } from "./theme-store";
import type { ChatMessageFile, ConversationMessage } from "@/types";

/**
 * The UI stores: what is open, what is selected, and which organization the
 * screen is showing.
 *
 * Most of it is a boolean with a name. Two are not, and both have a rule worth
 * pinning: the organization store remembers the selection across reloads but
 * deliberately forgets which organizations were refused, and the theme resolves
 * "system" against the browser rather than storing a guess.
 */
describe("the two sidebars", () => {
  it("opens, closes and toggles independently of each other", () => {
    // Two stores rather than one because the chat's own sidebar and the app's
    // navigation are open on the same screen at the same time.
    useSidebarStore.getState().open();
    expect(useSidebarStore.getState().isOpen).toBe(true);
    expect(useChatSidebarStore.getState().isOpen).toBe(false);

    useSidebarStore.getState().toggle();
    expect(useSidebarStore.getState().isOpen).toBe(false);

    useChatSidebarStore.getState().toggle();
    expect(useChatSidebarStore.getState().isOpen).toBe(true);

    useChatSidebarStore.getState().open();
    expect(useChatSidebarStore.getState().isOpen).toBe(true);

    useChatSidebarStore.getState().close();
    useSidebarStore.getState().close();
    expect(useChatSidebarStore.getState().isOpen).toBe(false);
    expect(useSidebarStore.getState().isOpen).toBe(false);
  });

  it("collapses the desktop column without touching the phone's drawer", () => {
    // Two different questions about one sidebar: whether a slide-over is open
    // on a phone, and whether the column is a rail on a desktop. They are
    // never both on screen, and only the second is worth remembering.
    useSidebarStore.setState({ isOpen: false, isCollapsed: false });

    useSidebarStore.getState().toggleCollapsed();
    expect(useSidebarStore.getState().isCollapsed).toBe(true);
    expect(useSidebarStore.getState().isOpen).toBe(false);

    useSidebarStore.getState().toggleCollapsed();
    expect(useSidebarStore.getState().isCollapsed).toBe(false);
  });

  it("remembers the phone mode, desktop preferences and groups without reopening the drawer", () => {
    // A preference that resets on every load is one nobody sets twice - but
    // restoring `isOpen` would open a drawer over a page somebody just
    // loaded, so it is the one thing not persisted.
    useSidebarStore.setState({
      isOpen: true,
      isCollapsed: true,
      chatNavigationExpanded: false,
      openGroups: [],
      closedGroups: [],
    });
    useSidebarStore.getState().toggleGroup("connections");
    useSidebarStore.getState().toggleChatNavigation();

    expect(useSidebarStore.getState().drawerMode).toBe("chat");
    useSidebarStore.getState().setDrawerMode("developer");
    const persisted = JSON.parse(window.localStorage.getItem("agenticos.sidebar") ?? "{}");

    expect(persisted.state).toEqual({
      drawerMode: "developer",
      isCollapsed: true,
      chatNavigationExpanded: true,
      openGroups: ["connections"],
      closedGroups: [],
    });

    useSidebarStore.getState().toggleGroup("connections");
    expect(useSidebarStore.getState().openGroups).toEqual([]);
  });
});

describe("the file preview panel", () => {
  const file: ChatMessageFile = {
    id: "f-1",
    filename: "invoice.pdf",
    mime_type: "application/pdf",
    file_type: "pdf",
  };

  it("is closed until a file is opened into it, and closed again after", () => {
    // A null id is the closed state rather than a separate flag, so the dialog
    // cannot be open with nothing in it.
    useFilePreviewStore.getState().setAvailable([file]);
    expect(useFilePreviewStore.getState().openId).toBeNull();

    useFilePreviewStore.getState().open(file);
    expect(useFilePreviewStore.getState().openId).toBe(file.id);

    useFilePreviewStore.getState().close();
    expect(useFilePreviewStore.getState().openId).toBeNull();
  });

  it("pages within the conversation's files rather than the caller's", () => {
    // Where a file was clicked is not a fact about which other files exist. The
    // panel used to pass the conversation's list and a message its own, so the
    // same file paged from one surface and not from the other.
    const other = { ...file, id: "f-2", filename: "notes.txt" };
    useFilePreviewStore.getState().setAvailable([file, other]);

    useFilePreviewStore.getState().open(other);
    expect(useFilePreviewStore.getState().openId).toBe("f-2");

    useFilePreviewStore.getState().select(0);
    expect(useFilePreviewStore.getState().openId).toBe(file.id);
  });

  it("holds an index the set does not have rather than opening nothing", () => {
    useFilePreviewStore.getState().setAvailable([file]);
    useFilePreviewStore.getState().open(file);

    useFilePreviewStore.getState().select(4);

    expect(useFilePreviewStore.getState().openId).toBe(file.id);
  });

  it("opens a file the conversation does not carry, alone", () => {
    // A surface can hold one the transcript does not; refusing to show it would
    // be worse than showing it by itself.
    useFilePreviewStore.getState().setAvailable([{ ...file, id: "f-9" }]);

    useFilePreviewStore.getState().open(file);

    expect(useFilePreviewStore.getState().available).toEqual([file]);
    expect(useFilePreviewStore.getState().openId).toBe(file.id);
  });
});

describe("the sources panel", () => {
  const source = { index: 1, type: "rag" as const, title: "handbook.pdf" };

  it("opens on the citation that was clicked", () => {
    useSourcesPanelStore.getState().open([source], 1);

    expect(useSourcesPanelStore.getState()).toMatchObject({
      isOpen: true,
      sources: [source],
      highlightedIndex: 1,
    });
  });

  it("highlights nothing when the whole list was asked for", () => {
    // Opening the panel from the message footer rather than from a citation.
    useSourcesPanelStore.getState().open([source]);

    expect(useSourcesPanelStore.getState().highlightedIndex).toBeNull();
  });

  it("toggles by answer identity rather than a recreated source array", () => {
    const panel = createSourcesPanelStore();
    const other = createSourcesPanelStore();
    panel.getState().toggle("answer-one", [source]);
    expect(panel.getState()).toMatchObject({ isOpen: true, messageId: "answer-one" });
    expect(other.getState().isOpen).toBe(false);
    panel.getState().toggle("answer-one", [{ ...source }]);
    expect(panel.getState()).toMatchObject({ isOpen: false, messageId: null });
    panel.getState().toggle("answer-one", [source]);
    panel.getState().toggle("answer-two", [source]);
    expect(panel.getState()).toMatchObject({ isOpen: true, messageId: "answer-two" });
    panel.getState().open([source], 1, "answer-two");
    panel.getState().toggle("answer-two", [source]);
    expect(panel.getState()).toMatchObject({ isOpen: false, highlightedIndex: null });
  });

  it("forgets the highlight on close but keeps the sources", () => {
    // Reopening for the same message must not re-highlight a citation nobody
    // clicked this time; the list itself is what the panel renders next.
    useSourcesPanelStore.getState().open([source], 1);

    useSourcesPanelStore.getState().close();

    expect(useSourcesPanelStore.getState()).toMatchObject({
      isOpen: false,
      highlightedIndex: null,
      sources: [source],
    });
  });
});

describe("the conversation selection", () => {
  const message = { id: "m-1", role: "user", content: "hi" } as ConversationMessage;

  beforeEach(() => useConversationStore.getState().reset());

  it("holds the selection, its messages and the state of the fetch", () => {
    useConversationStore.getState().setCurrentConversationId("c-1");
    useConversationStore.getState().setCurrentMessages([message]);
    useConversationStore.getState().setLoading(true);
    useConversationStore.getState().setError("Could not load");

    expect(useConversationStore.getState()).toMatchObject({
      currentConversationId: "c-1",
      currentMessages: [message],
      isLoading: true,
      error: "Could not load",
    });
  });

  it("adopts a server-created conversation atomically and clears that fact on navigation or reset", () => {
    const states: unknown[] = [];
    const unsubscribe = useConversationStore.subscribe((state) => {
      states.push([state.currentConversationId, state.createdConversationId]);
    });
    useConversationStore.getState().adoptCreatedConversation("c-new");
    expect(states).toEqual([["c-new", "c-new"]]);
    useConversationStore.getState().setCurrentConversationId("c-new");
    expect(useConversationStore.getState().createdConversationId).toBe("c-new");
    useConversationStore.getState().setCurrentConversationId("c-other");
    expect(useConversationStore.getState().createdConversationId).toBeNull();
    useConversationStore.getState().adoptCreatedConversation("c-next");
    useConversationStore.getState().reset();
    expect(useConversationStore.getState().createdConversationId).toBeNull();
    unsubscribe();
  });

  it("appends a message to the loaded history", () => {
    useConversationStore.getState().setCurrentMessages([message]);

    useConversationStore.getState().addMessage({ ...message, id: "m-2" });

    expect(useConversationStore.getState().currentMessages.map((msg) => msg.id)).toEqual([
      "m-1",
      "m-2",
    ]);
  });

  it("appends to a history that was never loaded", () => {
    // A persisted store from an older build has no `currentMessages` at all, and
    // spreading `undefined` throws rather than starting a list.
    useConversationStore.setState({
      currentMessages: undefined as unknown as ConversationMessage[],
    });

    useConversationStore.getState().addMessage(message);

    expect(useConversationStore.getState().currentMessages).toEqual([message]);
  });

  it("resets everything at once, which is what switching conversations does", () => {
    // Leaving the previous conversation's messages behind renders them under the
    // new title while the fetch is in flight.
    useConversationStore.getState().setCurrentConversationId("c-1");
    useConversationStore.getState().setCurrentMessages([message]);
    useConversationStore.getState().setError("stale");

    useConversationStore.getState().reset();

    expect(useConversationStore.getState()).toMatchObject({
      currentConversationId: null,
      currentMessages: [],
      isLoading: false,
      error: null,
    });
  });
});

describe("the active organization", () => {
  beforeEach(() => useOrgStore.setState({ activeOrgId: null, refusedOrgIds: [] }));

  it("holds which organization the screen is showing", () => {
    useOrgStore.getState().setActiveOrgId("org-1");
    expect(useOrgStore.getState().activeOrgId).toBe("org-1");

    useOrgStore.getState().setActiveOrgId(null);
    expect(useOrgStore.getState().activeOrgId).toBeNull();
  });

  it("records an organization the server refused, once", () => {
    // The list is read by both "pick a default" and "recover from a refusal", so
    // a duplicate entry is how those two start handing the selection back and
    // forth.
    useOrgStore.getState().markOrgRefused("org-2");
    useOrgStore.getState().markOrgRefused("org-2");

    expect(useOrgStore.getState().refusedOrgIds).toEqual(["org-2"]);
  });

  it("keeps the refusals of this session in order", () => {
    useOrgStore.getState().markOrgRefused("org-2");
    useOrgStore.getState().markOrgRefused("org-3");

    expect(useOrgStore.getState().refusedOrgIds).toEqual(["org-2", "org-3"]);
  });

  it("persists the selection and never the refusals", () => {
    // A refusal is a fact about right now: re-adding the member has to be enough
    // to make the organization usable again, without anybody clearing storage.
    const persisted = useOrgStore.persist.getOptions().partialize?.({
      ...useOrgStore.getState(),
      activeOrgId: "org-1",
      refusedOrgIds: ["org-2"],
    }) as Record<string, unknown>;

    expect(persisted).toEqual({ activeOrgId: "org-1" });
  });
});

describe("the theme", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("starts on the system's preference", () => {
    expect(useThemeStore.getState().theme).toBe("system");
  });

  it("holds an explicit choice", () => {
    useThemeStore.getState().setTheme("dark");
    expect(useThemeStore.getState().theme).toBe("dark");

    useThemeStore.getState().setTheme("system");
  });

  it("resolves an explicit choice to itself", () => {
    expect(getResolvedTheme("dark")).toBe("dark");
    expect(getResolvedTheme("light")).toBe("light");
  });

  it("resolves 'system' to light where there is no browser to ask", () => {
    // Rendered on the server, where the class has to be decided before anything
    // knows the visitor's preference.
    vi.stubGlobal("window", undefined);

    expect(getResolvedTheme("system")).toBe("light");
  });

  it("resolves 'system' by asking the browser, every time", () => {
    // Not stored: somebody changing their OS theme with the tab open expects the
    // page to follow.
    vi.stubGlobal("matchMedia", vi.fn().mockReturnValue({ matches: true }));
    expect(getResolvedTheme("system")).toBe("dark");

    vi.stubGlobal("matchMedia", vi.fn().mockReturnValue({ matches: false }));
    expect(getResolvedTheme("system")).toBe("light");
  });
});

describe("useChatBandsStore", () => {
  it("starts with no choice recorded, so every band follows the default", () => {
    expect(DEFAULT_COLLAPSED_BANDS).toEqual(["week", "month", "older"]);
    expect(useChatBandsStore.getInitialState().folded).toEqual([]);
    expect(useChatBandsStore.getInitialState().opened).toEqual([]);
  });

  it("drops a layout that stored the default folds as the reader's own", async () => {
    localStorage.setItem(
      "chat-collapsed-bands",
      JSON.stringify({ state: { collapsed: ["week", "month", "older"] }, version: 1 }),
    );
    await useChatBandsStore.persist.rehydrate();
    expect(useChatBandsStore.getState().folded).toEqual([]);
    expect(useChatBandsStore.getState().opened).toEqual([]);
  });

  it("records a fold and an open as the reader's, from how the band is drawn", () => {
    useChatBandsStore.setState({ folded: [], opened: [] });
    useChatBandsStore.getState().toggle("today", false);
    useChatBandsStore.getState().toggle("older", true);
    expect(useChatBandsStore.getState().folded).toEqual(["today"]);
    expect(useChatBandsStore.getState().opened).toEqual(["older"]);

    useChatBandsStore.getState().toggle("today", true);
    expect(useChatBandsStore.getState().folded).toEqual([]);
    expect(useChatBandsStore.getState().opened).toEqual(["older", "today"]);

    // Folding one the reader had opened moves it across, leaving the others.
    useChatBandsStore.setState({ folded: ["week"], opened: ["older", "today"] });
    useChatBandsStore.getState().toggle("older", false);
    expect(useChatBandsStore.getState().folded).toEqual(["week", "older"]);
    expect(useChatBandsStore.getState().opened).toEqual(["today"]);
  });
});

it("remembers an explicit knowledge closure across reloads and lets it reopen", async () => {
  useSidebarStore.setState({ openGroups: ["connections"], closedGroups: [] });
  useSidebarStore.getState().toggleGroup("knowledge");
  expect(useSidebarStore.getState().closedGroups).toEqual(["knowledge"]);
  const saved = window.localStorage.getItem("agenticos.sidebar");
  if (saved === null) throw new Error("Sidebar preferences were not persisted");
  useSidebarStore.setState({ closedGroups: [] });
  window.localStorage.setItem("agenticos.sidebar", saved);
  await useSidebarStore.persist.rehydrate();
  expect(useSidebarStore.getState().closedGroups).toEqual(["knowledge"]);
  expect(useSidebarStore.getState().openGroups).toEqual(["connections"]);
  useSidebarStore.getState().toggleGroup("knowledge");
  expect(useSidebarStore.getState().closedGroups).toEqual([]);
  expect(useSidebarStore.getState().openGroups).toEqual(["connections", "knowledge"]);
});

it("retains older connection preferences when explicit closures are not stored yet", async () => {
  useSidebarStore.setState({ closedGroups: [] });
  window.localStorage.setItem(
    "agenticos.sidebar",
    JSON.stringify({
      state: { isCollapsed: true, openGroups: ["connections", "organization"] },
      version: 0,
    }),
  );
  await useSidebarStore.persist.rehydrate();
  expect(useSidebarStore.getState().openGroups).toEqual(["connections", "organization"]);
  expect(useSidebarStore.getState().closedGroups).toEqual([]);
  expect(useSidebarStore.getState().isCollapsed).toBe(true);
});

it("can close an explicitly opened sidebar group without duplicating stored preferences", () => {
  useSidebarStore.setState({ openGroups: ["connections"], closedGroups: ["organization"] });
  useSidebarStore.getState().toggleGroup("connections");
  expect(useSidebarStore.getState().openGroups).toEqual([]);
  expect(useSidebarStore.getState().closedGroups).toEqual(["organization", "connections"]);
  useSidebarStore.getState().toggleGroup("connections");
  expect(useSidebarStore.getState().openGroups).toEqual(["connections"]);
  expect(useSidebarStore.getState().closedGroups).toEqual(["organization"]);
});

it("toggles one browser panel while explicit tab selection remains idempotent", () => {
  const panel = createBrowserPanelStore();
  const other = createBrowserPanelStore();
  panel.getState().open("browse-one");
  panel.getState().open("browse-one");
  expect(panel.getState().openCallId).toBe("browse-one");
  panel.getState().toggle("browse-one");
  expect(panel.getState().openCallId).toBeNull();
  panel.getState().toggle("browse-one");
  panel.getState().toggle("browse-two");
  expect(panel.getState().openCallId).toBe("browse-two");
  expect(other.getState().openCallId).toBeNull();
});
