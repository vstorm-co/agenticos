import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, expect, it, vi } from "vitest";
import messages from "../../../messages/en.json";
import { apiClient } from "@/lib/api-client";
import type { RagCall } from "@/types/rag-activity";
import { FocusedCall } from "./focused-call";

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
const close = vi.fn();
const focusRun = vi.fn();

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={messages}>
        <FocusedCall callId="one" onFocusRun={focusRun} onClose={close} />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

it("shows the picture that was sent and the answer, and closes", async () => {
  const user = userEvent.setup();
  const get = vi.spyOn(apiClient, "get").mockResolvedValueOnce({
    ...call,
    request: { prompt: "Describe the illustration", image: "data:image/png;base64,cG5n" },
    response: "A red bicycle.",
  });
  show();
  expect(await screen.findByText("A red bicycle.")).toBeVisible();
  expect(screen.getByText("Completed")).toBeVisible();
  expect(screen.getByText("Describe the illustration")).toBeVisible();
  expect(screen.getByRole("img", { name: "Model request" })).toHaveAttribute(
    "src",
    "data:image/png;base64,cG5n",
  );
  expect(get).toHaveBeenLastCalledWith("/runs/rag/one");
  await user.click(screen.getByRole("tab", { name: "What went in" }));
  const input = within(screen.getByRole("tabpanel"));
  expect(input.getByText("Describe the illustration")).toBeVisible();
  expect(input.getByRole("img", { name: "Model request" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Close the run detail" }));
  expect(close).toHaveBeenCalled();
});

it("keeps vectors folded and distinguishes a truncated recording from a failure", async () => {
  const row = { ...call, operation: "embedding", truncated: true, input_count: 2 };
  vi.spyOn(apiClient, "get").mockResolvedValueOnce({
    ...row,
    request: { input: ["First chunk", "Second chunk"] },
    response: [[0.01234], [0.12345]],
  });
  show();
  expect(await screen.findByText("Document embeddings")).toBeVisible();
  expect(screen.getByText("First chunk")).toBeVisible();
  expect(screen.getByText(/16 MiB/)).toBeVisible();
  expect(screen.queryByText("0.01234")).not.toBeInTheDocument();
});

it("says when a call could not be read", async () => {
  vi.spyOn(apiClient, "get").mockRejectedValueOnce(new Error("not available"));
  show();
  expect(await screen.findByText("Could not load model calls")).toBeVisible();
});

it("asks again for a call it could not read", async () => {
  const user = userEvent.setup();
  const get = vi
    .spyOn(apiClient, "get")
    .mockRejectedValueOnce(new Error("detail unavailable"))
    .mockResolvedValueOnce({ ...call, request: null, response: "An illustration." });
  show();

  await user.click(await screen.findByRole("button", { name: "Try again" }));

  expect(await screen.findByText("An illustration.")).toBeVisible();
  expect(screen.queryByText("Could not load model calls")).not.toBeInTheDocument();
  expect(get.mock.calls.map(([url]) => url)).toEqual(["/runs/rag/one", "/runs/rag/one"]);
});

it("shows a failed search without inventing a source document, usage or response", async () => {
  const failed: RagCall = {
    ...call,
    operation: "search_embedding",
    document_id: null,
    document_name: null,
    input_tokens: null,
    output_tokens: null,
    error: "ProviderTimeout",
  };
  vi.spyOn(apiClient, "get").mockResolvedValueOnce({
    ...failed,
    request: "shipping time",
    response: null,
  });
  show();
  expect(await screen.findByText("ProviderTimeout")).toBeVisible();
  expect(screen.getByText("Failed")).toBeVisible();
  expect(screen.queryByText("Tokens")).not.toBeInTheDocument();
  expect(screen.getByText("shipping time")).toBeVisible();
  expect(screen.queryByText("Synthetic.pdf")).not.toBeInTheDocument();
  expect(screen.queryByText("Model response")).not.toBeInTheDocument();
});

it("leads back to the run it served, and offers no input that was not recorded", async () => {
  vi.spyOn(apiClient, "get").mockResolvedValueOnce({
    ...call,
    run_id: "run-7",
    cost_usd: "0.0004",
    output_tokens: null,
    request: null,
    response: { answer: "Forty two" },
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Open the run it came from" }));
  expect(focusRun).toHaveBeenCalledExactlyOnceWith("run-7");
  expect(screen.getByText("$0.0004")).toBeVisible();
  expect(screen.queryByRole("tab", { name: "What went in" })).not.toBeInTheDocument();
});

it("folds a document sent in many pieces", async () => {
  vi.spyOn(apiClient, "get").mockResolvedValueOnce({
    ...call,
    request: { input: Array.from({ length: 6 }, (_, index) => `Piece ${index}`) },
    response: null,
  });
  show();
  expect(await screen.findByText("Piece 0", { selector: "p" }).catch(() => null)).toBeNull();
  expect(screen.getByText(/input/)).toBeVisible();
});

it.each([
  [{ prompt: "  " }, "An illustration."],
  [42, "An illustration."],
  [{ size: 512 }, "An illustration."],
])("shows a request that is not words as what was recorded", async (request, response) => {
  vi.spyOn(apiClient, "get").mockResolvedValueOnce({ ...call, request, response });
  show();
  expect(await screen.findByText("An illustration.")).toBeVisible();
  expect(screen.getByText("Completed")).toBeVisible();
});
