import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { KnowledgeFreshnessWidget } from "./knowledge-freshness";

const useSyncSourcesMock = vi.fn();
const listKnowledgeBasesMock = vi.fn();
vi.mock("@/hooks", () => ({ useSyncSources: () => useSyncSourcesMock() }));
vi.mock("@/lib/knowledge-bases", () => ({
  listKnowledgeBases: () => listKnowledgeBasesMock(),
}));

beforeEach(() => {
  listKnowledgeBasesMock.mockResolvedValue([]);
});

const source = (fields: Record<string, unknown>) => ({
  id: "source-1",
  name: "Handbook",
  knowledge_base_id: "kb-1",
  last_sync_status: "done",
  last_error: null,
  last_sync_at: "2026-11-01T00:00:00Z",
  ...fields,
});

function renderWidget() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <NextIntlClientProvider locale="en" messages={messages}>
        <KnowledgeFreshnessWidget
          title="Knowledge sync"
          hint=""
          period={{ preset: "30d", from: "2026-10-10", to: "2026-11-09" }}
        />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

it.each(["error", "done"])("presents the worker's %s sync status", async (status) => {
  useSyncSourcesMock.mockReturnValue({
    sources: [
      source({
        last_sync_status: status,
        last_error: status === "error" ? "The source could not be reached" : null,
      }),
    ],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  renderWidget();
  const labels = messages.dashboard.widgets["knowledge-freshness"];
  expect(
    await screen.findByText(status === "error" ? labels.failing : labels.fresh),
  ).toBeInTheDocument();
  if (status === "error") {
    expect(screen.getByText("The source could not be reached")).toBeInTheDocument();
    expect(screen.queryByText(labels.fresh)).not.toBeInTheDocument();
  }
});

it("leaves out the sources of an archived knowledge base", async () => {
  listKnowledgeBasesMock.mockResolvedValue([
    { id: "kb-1", archived_at: "2026-11-30T00:00:00Z" },
    { id: "kb-2", archived_at: null },
  ]);
  useSyncSourcesMock.mockReturnValue({
    sources: [
      source({}),
      source({ id: "source-2", name: "Wiki", knowledge_base_id: "kb-2" }),
      source({ id: "source-3", name: "Template", knowledge_base_id: null }),
    ],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  renderWidget();

  expect(await screen.findByText("Wiki")).toBeInTheDocument();
  expect(screen.queryByText("Handbook")).not.toBeInTheDocument();
  expect(screen.getByText("Template")).toBeInTheDocument();
});

it("shows no source until the bases are read, and retries both reads when they fail", async () => {
  const refetch = vi.fn();
  listKnowledgeBasesMock.mockRejectedValueOnce(new Error("down"));
  useSyncSourcesMock.mockReturnValue({
    sources: [source({})],
    isLoading: false,
    error: null,
    refetch,
  });
  renderWidget();

  expect(screen.queryByText("Handbook")).not.toBeInTheDocument();
  await userEvent.click(
    await screen.findByRole("button", { name: messages.dashboard.errors.retry }),
  );

  expect(refetch).toHaveBeenCalled();
  expect(await screen.findByText("Handbook")).toBeInTheDocument();
});
