import { afterEach, describe, expect, it, vi } from "vitest";

import { updateWidget, widgetChats, updateWidgetChats } from "./widget";

afterEach(() => {
  delete window.__TAURI__;
});

describe("updateWidget", () => {
  it("hands the app the counts", async () => {
    const invoke = vi.fn(async () => null);
    window.__TAURI__ = { core: { invoke }, event: { listen: vi.fn() } };
    await updateWidget({ approvals: 2, running: 1, budget_left: 64 });
    expect(invoke).toHaveBeenCalledWith("update_widget", {
      glance: { approvals: 2, running: 1, budget_left: 64 },
    });
  });
});

it("only shares two recent agent labels and times from visible, unmuted personal chats", () => {
  const chat = {
    id: "a",
    user_id: "owner",
    agents: [{ name: "Studio", id: "agent", slug: "studio", has_avatar: false }],
    created_at: "2026-01-01T10:00:00Z",
    updated_at: null,
    is_archived: false,
    title: "Private",
  };
  const rows = [
    chat,
    { ...chat, id: "b", updated_at: "2026-01-01T11:00:00Z" },
    { ...chat, id: "c", updated_at: "2026-01-01T12:00:00Z" },
    ...[
      { is_archived: true },
      { user_id: "another" },
      { origin: "api" as const },
      { agents: [] },
      { id: "muted" },
      { updated_at: "invalid" },
    ].map((extra) => ({ ...chat, id: "excluded", updated_at: "2026-01-02T12:00:00Z", ...extra })),
  ];
  const prefs = { hide_previews: false, muted_conversations: ["muted"] };
  expect(widgetChats(rows, prefs, "owner")).toEqual([
    { id: "c", agent: "Studio", updated: Date.parse("2026-01-01T12:00:00Z") / 1000 },
    { id: "b", agent: "Studio", updated: Date.parse("2026-01-01T11:00:00Z") / 1000 },
  ]);
  expect(widgetChats(rows, { ...prefs, hide_previews: true }, "owner")).toEqual([]);
  expect(widgetChats(rows, undefined, "owner")).toEqual([]);
  expect(widgetChats(rows, prefs, undefined)).toEqual([]);
  expect(widgetChats(undefined, prefs, "owner")).toEqual([]);
});

it("can remove chat previews without replacing the last good counts", async () => {
  const invoke = vi.fn();
  window.__TAURI__ = { core: { invoke }, event: { listen: vi.fn() } };
  await updateWidgetChats([]);
  expect(invoke).toHaveBeenCalledWith("update_widget", { glance: { recent: [] } });
});
