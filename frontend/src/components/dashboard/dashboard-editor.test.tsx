import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LayoutItem } from "@/lib/dashboard/layouts";
import { sanitizeEntries, type StoredEntry } from "@/lib/dashboard/preference";
import { WIDGETS } from "@/lib/dashboard/registry";
import { DashboardEditor } from "./dashboard-editor";

const phone = vi.hoisted(() => ({ value: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => phone.value }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({ agents: [{ id: "a1", slug: "s", name: "Support" }] }),
}));
vi.mock("@/hooks/use-members", () => ({
  useMembers: () => ({ members: [{ user_id: "u1", full_name: "Ann Lee", email: "a@x.io" }] }),
}));
vi.mock("@/hooks", () => ({
  useAgents: () => ({ agents: [{ id: "a1", slug: "s", name: "Support" }] }),
  useMembers: () => ({ members: [{ user_id: "u1", full_name: "Ann Lee", email: "a@x.io" }] }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("./widgets", async () => {
  const { WIDGET_IDS } = await import("@/lib/dashboard/registry");
  const { WidgetFrame } = await import("./widget-frame");
  return {
    WIDGET_COMPONENTS: Object.fromEntries(
      WIDGET_IDS.map((id) => [
        id,
        ({ title }: { title: string }) => <WidgetFrame title={title}>live</WidgetFrame>,
      ]),
    ),
  };
});

const DEFAULT: LayoutItem[] = [
  { widget: "summary", span: "s8" },
  { widget: "spend", span: "s4" },
];
const calls = {
  onSave: vi.fn(async (_entries: StoredEntry[]) => true),
  onReset: vi.fn(async () => {}),
  onCancel: vi.fn(),
  onSaveAsPreset: vi.fn(async () => {}),
  onDeletePreset: vi.fn(async () => {}),
};

function edit(initial: LayoutItem[] = DEFAULT) {
  render(
    <DashboardEditor
      view="Organization"
      initialEntries={initial}
      defaultEntries={DEFAULT}
      catalog={[WIDGETS.summary, WIDGETS.spend, WIDGETS.runs, WIDGETS.agents]}
      period={{ preset: "30d", from: "2026-07-07", to: "2026-08-05" }}
      presets={[{ id: "p1", name: "Monday", entries: [{ widget: "runs", span: "s12" }] } as never]}
      draftOf={sanitizeEntries}
      {...calls}
    />,
  );
}
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const saved = async () => {
  await press("Save");
  return calls.onSave.mock.lastCall?.[0];
};
const settings = (title: string) => press(`Settings for ${title}`);

beforeEach(() => {
  vi.clearAllMocks();
  phone.value = false;
});

describe("arranging on the cards themselves", () => {
  it("moves, widens and removes a card from its menu, and stores it on Save", async () => {
    edit();
    await settings("Costs");
    await press("Move back");
    await userEvent.click(screen.getByRole("radio", { name: "Full" }));
    expect(calls.onSave).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(await saved()).toEqual([
      { widget: "spend", span: "s12" },
      { widget: "summary", span: "s8" },
    ]);
  });

  it("forgets the arrangement instead of storing a copy of the default", async () => {
    edit([{ widget: "runs", span: "s6" }]);
    await press("Layouts");
    await press("Default");
    await press("Save");
    expect(calls.onReset).toHaveBeenCalledOnce();
    expect(calls.onSave).not.toHaveBeenCalled();
  });

  it("narrows a card to an agent and back to all of them", async () => {
    edit([{ widget: "runs", span: "s8" }]);
    await settings("Runs");
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(await screen.findByRole("option", { name: "Support" }));
    await userEvent.keyboard("{Escape}");
    expect((await saved())?.[0]?.options).toMatchObject({ agent_id: "a1" });

    await settings("Runs");
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(await screen.findByRole("option", { name: "All" }));
    await userEvent.keyboard("{Escape}");
    expect((await saved())?.[0]?.options).toBeUndefined();
  });

  it("adds a card from the catalog and takes it back with the next press", async () => {
    edit();
    await userEvent.click(screen.getAllByRole("button", { name: "Add widget" })[0]!);
    const catalog = within(await screen.findByRole("dialog"));
    const card = catalog.getByRole("button", { name: "Agents" });
    await userEvent.click(card);
    expect(card).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(card);
    expect(card).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(card);
    await userEvent.keyboard("{Escape}");
    expect((await saved())?.map((entry) => entry.widget)).toEqual(["summary", "spend", "agents"]);
  });

  it("names a section, folds it, and keeps its cards when it is removed", async () => {
    edit();
    await press("Add section");
    await userEvent.type(screen.getByRole("textbox", { name: "Section name" }), "Money");
    await settings("Money");
    await userEvent.click(await screen.findByRole("menuitem", { name: "Collapse" }));
    expect((await saved())?.at(-1)).toEqual({ kind: "section", label: "Money", collapsed: true });

    await settings("Money");
    await userEvent.click(await screen.findByRole("menuitem", { name: "Remove section" }));
    await settings("Costs");
    await press("Move back");
    await userEvent.keyboard("{Escape}");
    expect((await saved())?.every((entry) => entry.kind !== "section")).toBe(true);
  });

  it("asks before a page built from nothing replaces the old one", async () => {
    edit();
    await press("Layouts");
    await press("Start empty");
    await userEvent.click(screen.getAllByRole("button", { name: "Add widget" })[0]!);
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Agents" }),
    );
    await userEvent.keyboard("{Escape}");
    await press("Save");
    expect(calls.onSave).not.toHaveBeenCalled();
    await press("Just use it");
    await waitFor(() => expect(calls.onSave).toHaveBeenCalledOnce());
  });

  it("loads a saved layout, and deletes one without leaving", async () => {
    edit();
    await press("Layouts");
    await press("Monday");
    expect(await saved()).toEqual([{ widget: "runs", span: "s12" }]);
    await press("Layouts");
    expect(screen.getByRole("button", { name: "Monday" })).toHaveAttribute("aria-pressed", "true");
    await press("Delete Monday");
    expect(calls.onDeletePreset).toHaveBeenCalledWith("p1");
  });

  it("widens a card by its corner, and a cancelled drag puts it back", async () => {
    edit();
    const corner = document.querySelector<HTMLElement>("[data-resize]")!;
    vi.spyOn(corner.parentElement!, "getBoundingClientRect").mockReturnValue({
      width: 800,
    } as DOMRect);
    fireEvent.pointerDown(corner, { clientX: 800 });
    fireEvent.pointerMove(window, { clientX: 1200 });
    fireEvent.pointerUp(window);
    expect((await saved())?.[0]).toEqual({ widget: "summary", span: "s12" });

    fireEvent.pointerDown(corner, { clientX: 800 });
    fireEvent.pointerMove(window, { clientX: 400 });
    fireEvent(window, new Event("pointercancel"));
    expect((await saved())?.[0]).toEqual({ widget: "summary", span: "s12" });
  });
});

describe("arranging on a phone", () => {
  it("is a list whose settings open under the card, without a width", async () => {
    phone.value = true;
    edit();
    const row = screen.getByRole("button", { name: "Settings for Costs" });
    expect(row).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(row);
    expect(screen.queryByText("Width")).toBeNull();
    await press("Move up");
    await press("Save");
    expect(calls.onSave.mock.lastCall?.[0]?.map((entry) => entry.widget)).toEqual([
      "spend",
      "summary",
    ]);
    await press("Cancel");
    expect(calls.onCancel).toHaveBeenCalledOnce();
  });
});
