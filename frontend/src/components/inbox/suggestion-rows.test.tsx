import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SuggestionRows } from "./suggestion-rows";
import type { Suggestion } from "@/lib/suggestions-api";

/**
 * The inbox's rows (#2301): urgent first, where each came from and when, what it
 * is about, and the same answers the chat's cards give - in the row.
 */

const state = vi.hoisted(() => ({
  accept: vi.fn(),
  dismiss: vi.fn(),
  dialogs: 0,
  phone: false,
  catalogLoading: false,
}));

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({ suggestions: [], accept: state.accept, dismiss: state.dismiss }),
}));
vi.mock("@/hooks", () => ({
  useMcpCatalog: () => ({
    servers: state.catalogLoading
      ? []
      : [{ key: "linear", name: "Linear", icon: "linear", url: null }],
    isLoading: state.catalogLoading,
  }),
}));
// Discussing a proposal opens AgenticOS through the locale-aware router.
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/triggers/trigger-form-dialog", () => ({
  TriggerFormDialog: ({ onCreated }: { onCreated?: () => void }) => {
    state.dialogs += 1;
    return (
      <div role="dialog">
        <button type="button" onClick={() => onCreated?.()}>
          create
        </button>
      </div>
    );
  },
}));
vi.mock("@/components/dashboard/agent-face", () => ({
  AgentFace: ({ agentId }: { agentId: string }) => <span>face of {agentId}</span>,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function item(id: string, overrides: Partial<Suggestion> = {}): Suggestion {
  return {
    id,
    kind: "routine",
    status: "open",
    title: `Title ${id}`,
    detail: null,
    payload: {},
    created_at: new Date().toISOString(),
    ...overrides,
  };
}

beforeEach(() => {
  state.phone = false;
  state.catalogLoading = false;
  state.accept.mockReset().mockResolvedValue(undefined);
  state.dismiss.mockReset().mockResolvedValue(undefined);
  state.dialogs = 0;
});

describe("SuggestionRows", () => {
  it("links a card to a new discussion without accepting or dismissing it", () => {
    const id = "f3333ec4-01dd-42d5-a543-af449cc44eda";
    render(<SuggestionRows items={[item(id)]} />);
    expect(screen.getByRole("link", { name: "Discuss" })).toHaveAttribute(
      "href",
      `/chat?new=inbox-${id}&discuss=${id}&answerer=agenticos`,
    );
    expect(state.accept).not.toHaveBeenCalled();
    expect(state.dismiss).not.toHaveBeenCalled();
  });

  it("leads a phone finding with its conversation and keeps a new discussion in the menu", async () => {
    state.phone = true;
    const id = "f3333ec4-01dd-42d5-a543-af449cc44eda";
    const chat = "94f1c95d-c042-467b-bd10-79d7ffedcc38";
    render(
      <SuggestionRows
        items={[item(id, { kind: "finding", payload: { conversation_id: chat } })]}
      />,
    );
    expect(screen.getByRole("link")).toHaveAttribute("href", "/chat?id=" + chat);
    await userEvent.click(screen.getByRole("button", { name: /More actions/ }));
    expect(await screen.findByRole("menuitem", { name: "Discuss with agent" })).toHaveAttribute(
      "href",
      `/chat?new=inbox-${id}&discuss=${id}&answerer=agenticos`,
    );
    expect(state.accept).not.toHaveBeenCalled();
    expect(state.dismiss).not.toHaveBeenCalled();
  });

  it("shows a suggestion in two lines, opens the rest in place and keeps its actions", async () => {
    const detail = "Full context and the requested next step.";
    render(<SuggestionRows items={[item("selected", { kind: "finding", detail })]} />);
    expect(screen.getByText(detail)).toHaveClass("line-clamp-2");
    const title = screen.getByRole("button", { name: "Title selected" });
    expect(title).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(title);
    expect(title).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText(detail)).toHaveLength(2);
    // Pressed again, it folds back to its two lines.
    await userEvent.click(title);
    expect(title).toHaveAttribute("aria-expanded", "false");
    await waitFor(() => expect(screen.getAllByText(detail)).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(state.accept).toHaveBeenCalledWith("selected");
  });

  it("wears the face of the agent whose watch found it", () => {
    render(<SuggestionRows items={[item("f", { kind: "finding", agent_id: "agent-7" })]} />);
    expect(screen.getByText("face of agent-7")).toBeInTheDocument();
  });

  it("keeps compact briefing actions while leaving details to the inbox", async () => {
    render(
      <SuggestionRows
        dense
        showDetails={false}
        items={[item("idea", { detail: "Long context" })]}
      />,
    );
    expect(screen.getByText("Title idea")).toBeVisible();
    expect(screen.queryByText("Long context")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(state.dismiss).toHaveBeenCalledWith("idea");
  });

  it("keeps an acknowledged finding actionable and labels its shared state", async () => {
    render(
      <SuggestionRows items={[item("ack", { kind: "finding", outcome_status: "acknowledged" })]} />,
    );
    expect(screen.getByText("Acknowledged")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "More actions for Title ack" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Not now" }));
    expect(state.dismiss).toHaveBeenCalledWith("ack");
  });
  it.each([false, true])(
    "uses the same attention badge in full and dense rows (dense=%s)",
    (dense) => {
      const { container } = render(
        <SuggestionRows items={[item("urgent", { urgent: true })]} dense={dense} />,
      );
      const priority = container.querySelector("[data-suggestion-priority]");
      expect(priority).toHaveTextContent("Urgent");
      expect(priority).toHaveClass("text-warning-ink", "bg-warning/12");
      expect(priority).not.toHaveClass("text-destructive-ink");
    },
  );

  it("leads with what cannot wait and says where each came from", async () => {
    render(
      <SuggestionRows
        items={[
          item("idea", { detail: "You asked for it four times" }),
          item("eng", {
            kind: "finding",
            urgent: true,
            payload: { server: "linear", url: "https://linear.app/x/ENG-1" },
          }),
          item("own", { kind: "finding", payload: { server: "intranet" } }),
        ]}
      />,
    );

    const rows = screen.getAllByRole("listitem");
    expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual([
      "Title eng",
      "Title idea",
      "Title own",
    ]);
    expect(rows[0]).toHaveTextContent("Urgent");
    expect(rows[0]).toHaveTextContent("Linear · just now");
    await userEvent.click(within(rows[0]!).getByRole("button", { name: "Title eng" }));
    expect(within(rows[0]!).getByRole("link", { name: "Title eng" })).toHaveAttribute(
      "href",
      "https://linear.app/x/ENG-1",
    );
    expect(rows[1]).toHaveTextContent("Routine idea · just now");
    expect(screen.getByText("You asked for it four times")).toHaveClass("line-clamp-2");
    // A watch on a server the catalog does not know is still a watch.
    expect(rows[2]).toHaveTextContent("Routine · just now");
    expect(within(rows[2]!).queryByRole("link", { name: /Title/ })).toBeNull();
  });

  it("answers in the row, and keeps one line of detail when dense", async () => {
    render(<SuggestionRows items={[item("idea", { detail: "Why" })]} dense />);

    expect(screen.getByText("Why")).toHaveClass("line-clamp-1");
    await userEvent.click(screen.getByRole("button", { name: "Set it up" }));
    expect(state.dialogs).toBeGreaterThan(0);
    expect(state.accept).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "create" }));
    expect(state.accept).toHaveBeenCalledWith("idea");
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(state.dismiss).toHaveBeenCalledWith("idea");
  });
});

it.each([
  "javascript:alert(1)",
  "data:text/html,unsafe",
  "/relative",
  "not a URL",
  "https://user:password@example.com",
])("does not turn an unsafe source URL into a clickable title: %s", (url) => {
  render(<SuggestionRows items={[item("unsafe", { kind: "finding", payload: { url } })]} />);
  expect(screen.queryByRole("link", { name: "Title unsafe" })).not.toBeInTheDocument();
  expect(screen.getByText("Title unsafe")).toBeInTheDocument();
});

it("opens an internal web service over HTTP as well", async () => {
  render(
    <SuggestionRows
      items={[
        item("internal", { kind: "finding", payload: { url: "http://intranet.example/task/1" } }),
      ]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Title internal" }));
  expect(screen.getByRole("link", { name: "Title internal" })).toHaveAttribute(
    "href",
    "http://intranet.example/task/1",
  );
});

it("opens the working chat without marking its draft as completed", async () => {
  const chat = "00000000-0000-4000-8000-000000000123";
  render(
    <SuggestionRows
      items={[item("draft", { kind: "finding", payload: { conversation_id: chat } })]}
    />,
  );
  expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", `/chat?id=${chat}`);
  expect(state.accept).not.toHaveBeenCalled();
});

it("opens the working chat from a dense row, beside taking the suggestion", async () => {
  const chat = "00000000-0000-4000-8000-000000000124";
  render(
    <SuggestionRows
      items={[item("draft", { kind: "finding", payload: { conversation_id: chat } })]}
      dense
    />,
  );
  expect(screen.getByRole("link", { name: "Open conversation" })).toHaveAttribute(
    "href",
    `/chat?id=${chat}`,
  );
  expect(state.accept).not.toHaveBeenCalled();
});

it("does not turn a malformed working chat reference into a navigation link", async () => {
  render(
    <SuggestionRows
      items={[
        item("bad", { kind: "finding", payload: { conversation_id: "https://evil.example" } }),
      ]}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "More actions for Title bad" }));
  expect(screen.queryByRole("link", { name: "Open" })).toBeNull();
});

it("links task titles to their table without a separate Open table action", async () => {
  const table = "00000000-0000-4000-8000-000000000123";
  render(
    <SuggestionRows items={[item("task", { kind: "finding", payload: { table_id: table } })]} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Title task" }));
  const link = screen.getByRole("link", { name: "Title task" });
  expect(link).toHaveAttribute("href", `/tables/${table}`);
  expect(link).not.toHaveAttribute("target");
  expect(screen.queryByText("Open table")).not.toBeInTheDocument();
});

it("reserves source metadata instead of painting a temporary routine label", () => {
  state.catalogLoading = true;
  const finding = item("loading-source", { kind: "finding", payload: { server: "linear" } });
  const view = render(<SuggestionRows items={[finding]} />);
  const row = screen.getByRole("listitem", { name: finding.title });
  expect(row.querySelector(".animate-pulse")).not.toBeNull();
  expect(row).not.toHaveTextContent("Routine");
  state.catalogLoading = false;
  view.rerender(<SuggestionRows items={[finding]} />);
  expect(row).toHaveTextContent("Linear");
});

it("labels personal proposals separately and records a decision without scheduling work", async () => {
  render(
    <SuggestionRows
      dense
      items={[
        item("personal", {
          kind: "personal",
          payload: { category: "routine", personal_context: true },
        }),
      ]}
    />,
  );
  expect(screen.getByText(/Personal suggestion/)).toBeInTheDocument();
  expect(screen.queryByText("Done")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Got it" }));
  expect(state.accept).toHaveBeenCalledWith("personal");
  expect(state.dialogs).toBe(0);
});
