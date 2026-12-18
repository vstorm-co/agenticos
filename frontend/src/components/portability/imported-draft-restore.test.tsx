import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api-client";
import { reviewImportedDraft, type DraftKind } from "@/lib/imported-draft";
import * as api from "@/lib/portability-api";
import { ImportedDraftRestore } from "./imported-draft-restore";

afterEach(() => vi.restoreAllMocks());

const agent = {
  kind: "agent",
  id: "imported",
  name: "Private copy",
  can_edit: true,
  visibility: "private",
  current_version_id: null,
  draft_spec: {
    name: "Private copy",
    description: "From export",
    instructions: "Restored",
    model_profile_id: "mapped",
  },
};
const destination = {
  ...agent,
  name: "Original",
  description: "Keep me",
  id: "existing",
  draft_revision: "reviewed",
};
async function choose(kind: DraftKind) {
  const key = kind + "/source";
  const resource = {
    key,
    kind,
    name: "Source",
    definition: null,
    references: [],
    included: [],
    source_id: null,
    source_parent_id: null,
    source_version: null,
  };
  vi.spyOn(api, "listImportDestinations").mockResolvedValue({
    items: [{ id: "existing", name: "Original" }],
    total: 1,
    searchable: false,
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ImportedDraftRestore
        receipt={{
          created: { [key]: "imported" },
          reused: { other: "reused" },
          skipped: [],
          roots: {},
        }}
        resources={[resource, { ...resource, name: "Reused", key: "other" }]}
      />
    </QueryClientProvider>,
  );
  await userEvent.click(screen.getByRole("combobox", { name: /Restore an existing draft/ }));
  expect(screen.queryByRole("option", { name: /Reused/ })).not.toBeInTheDocument();
  await userEvent.click(await screen.findByRole("option", { name: /Source/ }));
  await userEvent.click(await screen.findByRole("combobox", { name: "Destination resource" }));
  await userEvent.click(await screen.findByRole("option", { name: "Original" }));
  await userEvent.click(screen.getByRole("button", { name: "Review replacement" }));
}
async function confirm() {
  const dialog = within(
    await screen.findByRole("dialog", { name: /Replace the draft of Original/ }),
  );
  const button = dialog.getByRole("button", { name: "Replace draft" });
  expect(button).toBeDisabled();
  await userEvent.type(dialog.getByRole("textbox"), "Original");
  await userEvent.click(button);
}
it("keeps the existing agent identity and only restores reviewed bindings after confirmation", async () => {
  const get = vi
    .spyOn(apiClient, "get")
    .mockResolvedValueOnce(agent)
    .mockResolvedValueOnce(destination);
  const put = vi.spyOn(apiClient, "put").mockResolvedValue({});
  await choose("agent");
  expect(get).toHaveBeenCalledWith("/agents/imported");
  expect(get).toHaveBeenCalledWith("/agents/existing");
  expect(put).not.toHaveBeenCalled();
  await confirm();
  expect(await screen.findByRole("status")).toHaveTextContent("Draft replaced");
  expect(put).toHaveBeenCalledWith("/agents/existing/draft", {
    spec: { ...agent.draft_spec, name: "Original", description: "Keep me" },
    expected_revision: "reviewed",
  });
});
it("offers no replacement when the receipt contains no new drafts", () => {
  render(
    <ImportedDraftRestore
      receipt={{ created: {}, reused: { original: "existing" }, roots: {}, skipped: [] }}
      resources={[]}
    />,
  );
  expect(screen.queryByRole("combobox")).toBeNull();
});

it("does not offer confirmation when the destination is read-only", async () => {
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce(agent)
    .mockResolvedValueOnce({ ...destination, can_edit: false });
  const put = vi.spyOn(apiClient, "put").mockResolvedValue({});
  await choose("agent");
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Choose a different editable destination",
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(put).not.toHaveBeenCalled();
});

it("discards the reviewed revision when the operator cancels a restore", async () => {
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce(agent)
    .mockResolvedValueOnce(destination)
    .mockResolvedValueOnce(agent)
    .mockResolvedValueOnce({ ...destination, draft_revision: "edited-since" });
  const put = vi.spyOn(apiClient, "put").mockResolvedValue({});
  await choose("agent");
  const dialog = await screen.findByRole("dialog", { name: /Replace the draft of Original/ });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(put).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Review replacement" }));
  await confirm();
  expect(await screen.findByRole("status")).toHaveTextContent("Draft replaced");
  expect(put).toHaveBeenCalledExactlyOnceWith(
    "/agents/existing/draft",
    expect.objectContaining({ expected_revision: "edited-since" }),
  );
});

it("requires a fresh workflow review after a failed revision check", async () => {
  const graph = { nodes: [{ id: "mapped" }] };
  vi.spyOn(apiClient, "get")
    .mockResolvedValueOnce({ ...agent, draft_graph: graph })
    .mockResolvedValueOnce({ ...destination, draft_revision: 7 });
  const patch = vi.spyOn(apiClient, "patch").mockRejectedValue(new Error("Conflict"));
  await choose("workflow");
  expect(patch).not.toHaveBeenCalled();
  await confirm();
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(patch).toHaveBeenCalledExactlyOnceWith("/workflows/existing/draft", {
    graph,
    expected_revision: 7,
  });
});
it("rejects the same resource, system agents, non-editable targets and empty workflows", async () => {
  const get = vi.spyOn(apiClient, "get");
  expect(await reviewImportedDraft("agent", "same", "same")).toBeNull();
  expect(get).not.toHaveBeenCalled();
  for (const target of [
    { ...destination, kind: "eval_judge" },
    { ...destination, can_edit: false },
    { ...destination, workflow_id: "owner" },
  ]) {
    get.mockResolvedValueOnce(agent).mockResolvedValueOnce(target);
    expect(await reviewImportedDraft("agent", "imported", "existing")).toBeNull();
  }
  get.mockResolvedValueOnce({ ...agent, draft_graph: null }).mockResolvedValueOnce(destination);
  expect(await reviewImportedDraft("workflow", "imported", "existing")).toBeNull();
});
