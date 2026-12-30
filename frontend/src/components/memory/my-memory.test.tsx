import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { MyMemory } from "./my-memory";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { useAgents } from "@/hooks/use-agents";
import { useOrgStore } from "@/stores";
import type { AgentUsage } from "@/types/agents";

const can = vi.fn(() => false);
const scopeOf = vi.fn<(permission: string) => string>((permission) =>
  permission === "context:view" && can() ? "shared" : "none",
);
const role = vi.fn(() => "viewer");
const visibleAgents = vi.fn((): AgentUsage[] => []);
vi.mock("./memory-object-library", () => ({
  MemoryObjectLibrary: ({
    library,
    initialObject,
  }: {
    library: string;
    initialObject?: string;
  }) => (
    <p>
      {library} objects {initialObject}
    </p>
  ),
  SharedMemoryClaims: () => <p>shared-claim-list</p>,
  SharedMemoryNotes: () => <p>shared-note-list</p>,
}));

const objectState = vi.hoisted(() => ({ count: 1 }));
const getMemoryObjects = vi.hoisted(() => vi.fn());
vi.mock("@/lib/memory-api", () => ({ getMemoryObjects }));
// The workspace asks whether any object exists before it offers the Objects tab.
vi.mock("@tanstack/react-query", () => ({
  useQuery: ({ queryFn }: { queryFn: () => unknown }) => {
    queryFn();
    return {
      data: { items: Array.from({ length: objectState.count }, () => ({})), next_cursor: null },
    };
  },
}));
vi.mock("./my-claims", () => ({ MyClaims: () => <p>memory-list</p> }));
vi.mock("./memory-operations", () => ({ MemoryOperations: () => <p>rule-and-backfill</p> }));
vi.mock("./my-notes", () => ({ MyNotes: () => <p>note-list</p> }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: vi.fn(() => ({ agents: visibleAgents() })),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can, scopeOf, role: role() }),
}));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

describe("memory workspace", () => {
  it("shows one section at a time, in one row of tabs, and switches to notes", async () => {
    const user = userEvent.setup();
    render(<MyMemory />);
    expect(useAgents).toHaveBeenCalledWith({ includeArchived: true, enabled: false });
    // Whether the Objects tab is worth offering is read from the library on screen.
    expect(getMemoryObjects).toHaveBeenCalledWith("personal", "", "all", null);
    const memories = screen.getByRole("tab", { name: "memories" });
    const notes = screen.getByRole("tab", { name: "notes" });
    expect(memories).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("memory-list")).toBeVisible();
    expect(screen.queryByText("note-list")).toBeNull();

    await user.click(notes);

    expect(notes).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("note-list")).toBeVisible();
    expect(screen.queryByText("memory-list")).toBeNull();
  });

  it("keeps whose memory it is behind the filter icon on a phone, on the tabs' line", async () => {
    const media = window.matchMedia.bind(window);
    vi.stubGlobal("matchMedia", (query: string) => ({
      ...media(query),
      matches: query === PHONE_QUERY,
    }));
    can.mockReturnValue(true);
    try {
      const user = userEvent.setup();
      render(<MyMemory />);
      expect(screen.queryByRole("button", { name: "organization" })).toBeNull();
      await user.click(screen.getByRole("button", { name: "filters" }));
      await user.click(screen.getByRole("button", { name: "organization" }));
      expect(screen.getByText("shared-claim-list")).toBeInTheDocument();
    } finally {
      can.mockReturnValue(false);
      vi.unstubAllGlobals();
    }
  });

  it("offers the Objects tab only once memories name an object", () => {
    objectState.count = 0;
    try {
      const view = render(<MyMemory />);
      expect(screen.queryByRole("tab", { name: "objects" })).toBeNull();
      objectState.count = 1;
      view.rerender(<MyMemory />);
      expect(screen.getByRole("tab", { name: "objects" })).toBeInTheDocument();
    } finally {
      objectState.count = 1;
    }
  });
});

it("keeps a reader with own scope in the personal library even on a shared link", () => {
  can.mockReturnValue(true);
  scopeOf.mockReturnValue("own");
  try {
    render(<MyMemory initialLibrary="organization" />);
    expect(screen.getByText("memory-list")).toBeVisible();
    expect(screen.queryByRole("button", { name: "organization" })).toBeNull();
    expect(screen.queryByText("shared-claim-list")).toBeNull();
  } finally {
    can.mockReturnValue(false);
    scopeOf.mockReset();
  }
});

it("opens a shared object deep link, switches libraries and discards the link on tenant change", async () => {
  const originalOrg = useOrgStore.getState().activeOrgId;
  can.mockReturnValue(true);
  try {
    useOrgStore.setState({ activeOrgId: "initial" });
    const user = userEvent.setup();
    render(<MyMemory initialLibrary="organization" initialObject="object-1" />);
    expect(screen.getByText("organization objects object-1")).toBeVisible();
    expect(useAgents).toHaveBeenCalledWith({ includeArchived: true, enabled: true });
    expect(screen.getByRole("tab", { name: "objects" })).toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByRole("tab", { name: "memories" }));
    expect(screen.getByText("shared-claim-list")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "personal" }));
    await user.click(screen.getByRole("tab", { name: "objects" }));
    expect(screen.getByText("personal objects")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "organization" }));
    expect(screen.getByText("organization objects")).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "notes" }));
    expect(screen.getByText("shared-note-list")).toBeVisible();
    act(() => useOrgStore.setState({ activeOrgId: "second" }));
    expect(screen.getByText("memory-list")).toBeVisible();
  } finally {
    can.mockReturnValue(false);
    act(() => useOrgStore.setState({ activeOrgId: originalOrg }));
  }
});

it("opens the object a link on the page points at, from whichever tab is open", async () => {
  const user = userEvent.setup();
  const { rerender } = render(<MyMemory initialLibrary="personal" />);
  await user.click(screen.getByRole("tab", { name: "notes" }));
  // "Open object" from a note changes only the query; the page renders again.
  rerender(<MyMemory initialLibrary="personal" initialObject="object-2" />);
  expect(screen.getByRole("tab", { name: "objects" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText("personal objects object-2")).toBeVisible();
});

it("reserves the Inbox rule and backfill controls for an organization owner", async () => {
  can.mockReturnValue(true);
  const { rerender } = render(<MyMemory initialLibrary="organization" />);
  try {
    expect(screen.queryByRole("button", { name: "title" })).toBeNull();
    role.mockReturnValue("owner");
    rerender(<MyMemory initialLibrary="organization" />);
    await userEvent.click(screen.getByRole("button", { name: "title" }));
    expect(screen.getByText("rule-and-backfill")).toBeVisible();
  } finally {
    can.mockReturnValue(false);
    role.mockReturnValue("viewer");
  }
});

it("offers personal creation and hides organization authoring from a reader", async () => {
  can.mockReturnValue(true);
  scopeOf.mockImplementation((permission) => (permission === "context:view" ? "shared" : "none"));
  visibleAgents.mockReturnValue([{ id: "agent-1", name: "Guide" }]);
  try {
    const user = userEvent.setup();
    const view = render(<MyMemory />);
    expect(screen.getByRole("button", { name: "addMemory" })).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "notes" }));
    expect(screen.getByRole("button", { name: "addNote" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "organization" }));
    expect(screen.queryByRole("button", { name: "addNote" })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "memories" }));
    expect(screen.queryByRole("button", { name: "addMemory" })).toBeNull();
    scopeOf.mockReturnValue("all");
    view.rerender(<MyMemory />);
    expect(screen.getByRole("button", { name: "addMemory" })).toBeVisible();
  } finally {
    can.mockReturnValue(false);
    scopeOf.mockReset();
    visibleAgents.mockReturnValue([]);
  }
});
