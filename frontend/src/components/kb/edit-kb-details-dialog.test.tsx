import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { UnsavedChangesGuard } from "@/components/layout/unsaved-changes-guard";
import { ApiError } from "@/lib/api-error";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { KnowledgeBase } from "@/types";
import { EditKBDetailsDialog } from "./edit-kb-details-dialog";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import { toast } from "sonner";

const KB = { id: "kb-1", name: "Team handbook", description: null } as KnowledgeBase;

function mount(onSave = vi.fn().mockResolvedValue({}), kb: KnowledgeBase = KB) {
  const onOpenChange = vi.fn();
  render(
    <>
      <EditKBDetailsDialog onOpenChange={onOpenChange} kb={kb} onSave={onSave} />
      <UnsavedChangesGuard />
    </>,
  );
  return { onOpenChange, onSave };
}

beforeEach(() => {
  vi.clearAllMocks();
  useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
});

it("renames and describes a collection, sending only what changed", async () => {
  const { onSave, onOpenChange } = mount();

  const name = screen.getByLabelText(/^Name/);
  await userEvent.clear(name);
  await userEvent.type(name, "Team handbook (2026)");
  await userEvent.type(screen.getByLabelText(/^Description/), "Policies for everyone");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(onSave).toHaveBeenCalledWith({
    name: "Team handbook (2026)",
    description: "Policies for everyone",
  });
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("leaves a description nobody touched alone", async () => {
  const { onSave } = mount();

  await userEvent.type(screen.getByLabelText(/^Name/), " v2");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(onSave).toHaveBeenCalledWith({ name: "Team handbook v2" });
});

it("keeps a refreshed name out of a description-only edit", async () => {
  const onSave = vi.fn().mockResolvedValue({});
  const onOpenChange = vi.fn();
  const { rerender } = render(
    <EditKBDetailsDialog onOpenChange={onOpenChange} kb={KB} onSave={onSave} />,
  );

  await userEvent.type(screen.getByLabelText(/^Description/), "New description");
  rerender(
    <EditKBDetailsDialog
      onOpenChange={onOpenChange}
      kb={{ ...KB, name: "Renamed in another session" }}
      onSave={onSave}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(onSave).toHaveBeenCalledWith({ description: "New description" });
});

it("clears a description with an empty one, since a null leaves it as it was", async () => {
  const { onSave } = mount(undefined, { ...KB, description: "Old words" });

  await userEvent.clear(screen.getByLabelText(/^Description/));
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(onSave).toHaveBeenCalledWith({ description: "" });
});

it("holds Save while the name is blank or nothing changed", async () => {
  mount();

  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  await userEvent.clear(screen.getByLabelText(/^Name/));
  await userEvent.type(screen.getByLabelText(/^Name/), "   ");
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
});

it("puts the server's refusal under the field it names and keeps the dialog open", async () => {
  const onSave = vi.fn().mockRejectedValue(
    new ApiError(422, "Validation failed", {
      error: {
        code: "VALIDATION_ERROR",
        message: "Validation failed",
        details: { fields: [{ field: "name", message: "Name is too long" }] },
      },
    }),
  );
  const { onOpenChange } = mount(onSave);

  await userEvent.type(screen.getByLabelText(/^Name/), " v2");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(await screen.findByText("Name is too long")).toBeVisible();
  expect(onOpenChange).not.toHaveBeenCalledWith(false);
  expect(toast.error).not.toHaveBeenCalled();
});

it("closes on Cancel when nothing changed", async () => {
  const { onOpenChange, onSave } = mount();

  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

  expect(onOpenChange).toHaveBeenCalledWith(false);
  expect(onSave).not.toHaveBeenCalled();
});

it("says a failure that names no field in a toast", async () => {
  const { onOpenChange } = mount(vi.fn().mockRejectedValue(new Error("Network down")));

  await userEvent.type(screen.getByLabelText(/^Name/), " v2");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  await vi.waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(onOpenChange).not.toHaveBeenCalledWith(false);
});

it("asks before throwing an edit away, and discards on request", async () => {
  const { onOpenChange, onSave } = mount();

  await userEvent.type(screen.getByLabelText(/^Name/), " v2");
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onOpenChange).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));

  expect(onOpenChange).toHaveBeenCalledWith(false);
  expect(onSave).not.toHaveBeenCalled();
});
