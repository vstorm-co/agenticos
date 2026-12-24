import { beforeEach, expect, it } from "vitest";
import { readChatLayout, useChatListPreferencesStore as store } from "./chat-sidebar-store";
beforeEach(() => {
  store.setState({ groupedByUser: {}, expandedByUser: {}, layoutByUser: {} });
  localStorage.removeItem("chat-list-preferences");
});
it("defaults to grouped without carrying another signed-in user's choice", () => {
  expect(store.getState().groupedByUser.alice ?? true).toBe(true);
  store.getState().setGrouped("alice", false);
  expect(store.getState().groupedByUser.alice).toBe(false);
  expect(store.getState().groupedByUser.bob ?? true).toBe(true);
  store.getState().setGrouped("bob", true);
  expect(store.getState().groupedByUser.alice).toBe(false);
});
it("restores a user's grouping choice across reloads", async () => {
  store.getState().setGrouped("alice", false);
  const saved = localStorage.getItem("chat-list-preferences");
  expect(saved).toContain("alice");
  store.setState({ groupedByUser: {} });
  localStorage.setItem("chat-list-preferences", saved!);
  await store.persist.rehydrate();
  expect(store.getState().groupedByUser.alice).toBe(false);
});
it("keeps the list open until somebody folds it, and keeps that per account", async () => {
  expect(store.getState().expandedByUser.alice ?? true).toBe(true);
  store.getState().setExpanded("alice", false);
  expect(store.getState().expandedByUser.bob ?? true).toBe(true);
  const saved = localStorage.getItem("chat-list-preferences");
  store.setState({ expandedByUser: {} });
  localStorage.setItem("chat-list-preferences", saved!);
  await store.persist.rehydrate();
  expect(store.getState().expandedByUser.alice).toBe(false);
});

it("persists only the reader's customized order, with an independent reset", async () => {
  const layout = { roomOrder: "unread" as const, agents: "below" as const };
  store.getState().setLayout("alice", layout);
  const saved = localStorage.getItem("chat-list-preferences");
  store.setState({ layoutByUser: {} });
  localStorage.setItem("chat-list-preferences", saved!);
  await store.persist.rehydrate();
  expect(readChatLayout(store.getState().layoutByUser.alice)).toEqual(layout);
  expect(store.getState().layoutByUser.bob).toBeUndefined();
  store.getState().setLayout("bob", { shared: false });
  store.getState().setLayout("alice", null);
  expect(store.getState().layoutByUser).toEqual({ bob: { shared: false } });
});

it("ignores invalid saved settings and keeps older accounts usable", () => {
  expect(readChatLayout(undefined)).toEqual({});
  expect(readChatLayout({ roomOrder: "unknown" })).toEqual({});
  expect(readChatLayout({ agents: "first" })).toEqual({});
});
