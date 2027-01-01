import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, expect, it, vi } from "vitest";
import messages from "../../../messages/en.json";
import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import { parseRunsTab } from "@/lib/runs/filter-params";
import type { RagCall } from "@/types/rag-activity";
import { RagActivityTab } from "./rag-activity-tab";

vi.mock("@/hooks", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/lib/file-access", async (original) => ({
  ...(await original<typeof import("@/lib/file-access")>()),
  saveBlob: vi.fn(),
}));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: { id: string } }) => unknown) =>
    select({ user: { id: "member" } }),
  useOrgStore: (select: (state: { activeOrgId: string }) => unknown) =>
    select({ activeOrgId: "org" }),
}));

const call: RagCall = {
  id: "one",
  document_id: "doc",
  document_name: "Synthetic.pdf",
  knowledge_base_id: "kb",
  run_id: null,
  operation: "image_description",
  provider: "local",
  model: "Synthetic model",
  input_count: 1,
  input_tokens: 42,
  output_tokens: 3,
  cost_usd: null,
  error: null,
  started_at: "2026-10-10T09:10:11Z",
  duration_ms: 25,
  truncated: false,
};
const from = "2026-10-01T00:00:00.000Z";
const to = "2026-10-31T23:59:59.999Z";

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={messages}>
        <RagActivityTab periodControl={null} from={from} to={to} />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

it("resolves a deep link only when the viewer may see runs", () => {
  expect(parseRunsTab("rag", false, true)).toBe("rag");
  expect(parseRunsTab("rag", true, false)).toBe("runs");
});

it("loads the requested period and fetches the picture and response only after a click", async () => {
  const user = userEvent.setup();
  const get = vi
    .spyOn(apiClient, "get")
    .mockResolvedValueOnce({ items: [call], total: 1 })
    .mockResolvedValueOnce({
      ...call,
      request: { prompt: "Describe the illustration", image: "data:image/png;base64,cG5n" },
      response: "A red bicycle.",
    });
  show();
  const row = await screen.findByText("Synthetic.pdf");
  expect(get).toHaveBeenCalledExactlyOnceWith("/runs/rag", {
    params: { started_from: from, started_to: to, skip: "0", limit: "50" },
  });
  await user.click(row);
  expect(await screen.findByText("A red bicycle.")).toBeVisible();
  expect(screen.getByText(/Describe the illustration/)).toBeVisible();
  expect(screen.getByRole("img", { name: "Model request" })).toHaveAttribute(
    "src",
    "data:image/png;base64,cG5n",
  );
  expect(get).toHaveBeenLastCalledWith("/runs/rag/one");
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("filters by operation and resets the page", async () => {
  const user = userEvent.setup();
  const get = vi
    .spyOn(apiClient, "get")
    .mockResolvedValueOnce({ items: [call], total: 1 })
    .mockResolvedValueOnce({ items: [], total: 0 });
  show();
  await screen.findByText("Synthetic.pdf");
  await user.click(screen.getByRole("combobox", { name: "Operation" }));
  await user.click(await screen.findByRole("option", { name: "Search embeddings" }));
  expect(await screen.findByText("No calls in this period")).toBeVisible();
  expect(get).toHaveBeenLastCalledWith("/runs/rag", {
    params: expect.objectContaining({ operation: "search_embedding", skip: "0" }),
  });
  const raw = vi.spyOn(apiClient, "raw").mockResolvedValue(new Response("id"));
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  expect(raw).toHaveBeenCalledWith("/runs/rag/export", {
    params: {
      operation: "search_embedding",
      started_from: from,
      started_to: to,
    },
  });
  await waitFor(() =>
    expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "model_calls_export.csv"),
  );
});

it("keeps vectors folded and distinguishes a truncated recording from a failure", async () => {
  const user = userEvent.setup();
  const row = { ...call, operation: "embedding", truncated: true, input_count: 2 };
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce({ items: [row], total: 1 })
    .mockResolvedValueOnce({
      ...row,
      request: { input: ["First chunk", "Second chunk"] },
      response: [[0.01234], [0.12345]],
    });
  show();
  await user.click(await screen.findByText("Synthetic.pdf"));
  expect(await screen.findByText(/First chunk/)).toBeVisible();
  expect(screen.getByText(/16 MiB/)).toBeVisible();
  expect(screen.queryByText("0.01234")).not.toBeInTheDocument();
});

it("shows a refused detail separately from a successful empty period", async () => {
  const user = userEvent.setup();
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce({ items: [{ ...call, error: "TimeoutError" }], total: 1 })
    .mockRejectedValueOnce(new Error("not available"));
  show();
  await user.click(await screen.findByText("Synthetic.pdf"));
  expect(await screen.findByText("Could not load model calls")).toBeVisible();
  expect(screen.queryByText("No calls in this period")).not.toBeInTheDocument();
});

it("retries only the failed RAG list or detail request and keeps the selected call", async () => {
  const user = userEvent.setup();
  const get = vi
    .spyOn(apiClient, "get")
    .mockRejectedValueOnce(new Error("list unavailable"))
    .mockResolvedValueOnce({ items: [call], total: 1 })
    .mockRejectedValueOnce(new Error("detail unavailable"))
    .mockResolvedValueOnce({ ...call, request: null, response: "An illustration." });
  show();

  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await user.click(await screen.findByText("Synthetic.pdf"));
  await user.click(await screen.findByRole("button", { name: "Try again" }));

  expect(await screen.findByText("An illustration.")).toBeVisible();
  expect(screen.queryByText("Could not load model calls")).not.toBeInTheDocument();
  expect(get.mock.calls.map(([url]) => url)).toEqual([
    "/runs/rag",
    "/runs/rag",
    "/runs/rag/one",
    "/runs/rag/one",
  ]);
});

it("shows a failed search without inventing a source document, usage or response", async () => {
  const user = userEvent.setup();
  const failed: RagCall = {
    ...call,
    operation: "search_embedding",
    document_id: null,
    document_name: null,
    input_tokens: null,
    output_tokens: null,
    error: "ProviderTimeout",
  };
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce({ items: [failed], total: 1 })
    .mockResolvedValueOnce({ ...failed, request: "shipping time", response: null });
  show();
  await user.click(await screen.findByText("Search embeddings"));
  expect(await screen.findByText("ProviderTimeout")).toBeVisible();
  expect(screen.getByText("shipping time")).toBeVisible();
  expect(screen.queryByText("Synthetic.pdf")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Model response" })).not.toBeInTheDocument();
});
