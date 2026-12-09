import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { createFromTemplate, StartWith } from "./start-with";
import { ApiError } from "@/lib/api-error";
import { createTable } from "@/lib/tables-api";

vi.mock("@/lib/tables-api", () => ({ createTable: vi.fn() }));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

it("gives up on numbering after twenty taken names, and never retries another refusal", async () => {
  vi.mocked(createTable).mockRejectedValue(new ApiError(409, "taken"));
  await expect(createFromTemplate("note", "Note")).rejects.toBeInstanceOf(ApiError);
  expect(createTable).toHaveBeenCalledTimes(20);
  expect(createTable).toHaveBeenLastCalledWith({ name: "Note 20", template: "note" });

  vi.mocked(createTable).mockClear();
  vi.mocked(createTable).mockRejectedValue(new ApiError(402, "Over quota"));
  await expect(createFromTemplate("note", "Note")).rejects.toBeInstanceOf(ApiError);
  expect(createTable).toHaveBeenCalledOnce();
});

it("shows a refused template as a toast and leaves the row usable", async () => {
  vi.mocked(createTable).mockRejectedValue(new ApiError(402, "Over quota"));
  const onCreated = vi.fn();
  render(
    <StartWith
      templates={[{ id: "note", columns: [], view_kinds: ["list"] }]}
      onCreated={onCreated}
      onTaskBoard={null}
      onBlank={vi.fn()}
    />,
  );

  await userEvent.click(screen.getByRole("button", { name: /^Note/ }));

  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(onCreated).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /^Note/ })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /^Task board/ })).not.toBeInTheDocument();
});

it("names a sprint template's work and its sprints in the reader's language", async () => {
  const table = { id: "t1" };
  vi.mocked(createTable)
    .mockRejectedValueOnce(new ApiError(409, "taken"))
    .mockResolvedValueOnce(table as never);
  const onCreated = vi.fn();
  render(
    <StartWith
      templates={[{ id: "sprint", columns: [], view_kinds: ["kanban"] }]}
      onCreated={onCreated}
      onTaskBoard={null}
      onBlank={vi.fn()}
    />,
  );

  await userEvent.click(screen.getByRole("button", { name: /^Sprints/ }));

  await waitFor(() => expect(onCreated).toHaveBeenCalledWith(table));
  expect(createTable).toHaveBeenLastCalledWith({
    name: "Backlog 2",
    template: "sprint",
    companion_name: "Sprints",
  });
});
