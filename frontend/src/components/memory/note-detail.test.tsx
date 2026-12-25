import { fireEvent, render as renderUI, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { act } from "@testing-library/react";
import { NoteDetail } from "./note-detail";
import { saveBlob } from "@/lib/file-access";
import { apiClient } from "@/lib/api-client";
import type { MemoryNote } from "@/lib/memory-api";
vi.mock("@/lib/file-access", async (original) => ({
  ...(await original<typeof import("@/lib/file-access")>()),
  saveBlob: vi.fn(),
}));
function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderUI(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

const note: MemoryNote = {
  id: "note",
  agent_id: "agent",
  agent_name: "Assistant",
  name: "checklist.md",
  content: "Zażółć — checklist",
  description: null,
  format: "md",
  kind: "note",
  created_at: "2026-11-06T00:00:00Z",
  updated_at: null,
  written_at: "2026-11-06T00:00:00Z",
  deactivated_at: null,
};
it("exports the current note as UTF-8 without a separate metadata tab", async () => {
  render(
    <NoteDetail
      note={note}
      onClose={vi.fn()}
      setActive={vi.fn()}
      remove={vi.fn()}
      update={vi.fn()}
    />,
  );
  expect(screen.queryByRole("tab", { name: "Memory details" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Download" }));
  const [blob, name] = vi.mocked(saveBlob).mock.calls[0]!;
  expect(name).toBe("checklist.md");
  expect(await blob.text()).toBe(note.content);
});
it("keeps a refused correction open and saves against the original revision", async () => {
  const close = vi.fn();
  const update = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
  const view = render(
    <NoteDetail note={note} onClose={close} setActive={vi.fn()} remove={vi.fn()} update={update} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Source" }));
  fireEvent.change(screen.getByRole("textbox", { name: /source/i }), {
    target: { value: "Corrected" },
  });
  view.rerender(
    <NoteDetail
      note={{ ...note, updated_at: "2026-11-14T00:00:00Z" }}
      onClose={close}
      setActive={vi.fn()}
      remove={vi.fn()}
      update={update}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(update).toHaveBeenCalledWith(note, "Corrected");
  expect(close).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(close).toHaveBeenCalledOnce());
});

it("closes an unchanged note without saving", async () => {
  const close = vi.fn();
  const update = vi.fn();
  render(
    <NoteDetail note={note} onClose={close} setActive={vi.fn()} remove={vi.fn()} update={update} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(close).toHaveBeenCalled();
  expect(update).not.toHaveBeenCalled();
});

it.each(["save", "discard"] as const)(
  "protects a corrected note during navigation: %s",
  async (decision) => {
    useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
    const close = vi.fn();
    const update = vi.fn().mockResolvedValue(true);
    render(
      <NoteDetail
        note={note}
        onClose={close}
        setActive={vi.fn()}
        remove={vi.fn()}
        update={update}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Source" }));
    fireEvent.change(screen.getByRole("textbox", { name: /source/i }), {
      target: { value: "Corrected" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(close).not.toHaveBeenCalled();
    await act(() => useUnsavedChangesStore.getState().answer(decision));
    expect(close).toHaveBeenCalled();
    if (decision === "save") expect(update).toHaveBeenCalledWith(note, "Corrected");
    else expect(update).not.toHaveBeenCalled();
  },
);

it("closes an unchanged note from the dialog escape key", async () => {
  const close = vi.fn();
  render(
    <NoteDetail
      note={note}
      onClose={close}
      setActive={vi.fn()}
      remove={vi.fn()}
      update={vi.fn()}
    />,
  );
  await userEvent.keyboard("{Escape}");
  expect(close).toHaveBeenCalled();
});

it("keeps a blank correction open when navigation asks it to save", async () => {
  useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
  const close = vi.fn();
  const update = vi.fn();
  render(
    <NoteDetail note={note} onClose={close} setActive={vi.fn()} remove={vi.fn()} update={update} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Source" }));
  fireEvent.change(screen.getByRole("textbox", { name: /source/i }), {
    target: { value: "   " },
  });
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await act(() => useUnsavedChangesStore.getState().answer("save"));
  expect(update).not.toHaveBeenCalled();
  expect(close).not.toHaveBeenCalled();
  expect(screen.getByRole("textbox", { name: /source/i })).toHaveValue("   ");
});

it("does not attribute manually added content to the selected agent", () => {
  render(
    <NoteDetail
      note={{ ...note, manually_created: true, written_at: null }}
      onClose={vi.fn()}
      setActive={vi.fn()}
      remove={vi.fn()}
      update={vi.fn()}
    />,
  );
  expect(screen.getByText("Assistant")).toBeVisible();
  expect(screen.queryByText(/Written by Assistant/)).toBeNull();
});
it("warns the person of flagged text in their note without holding it back", async () => {
  const get = vi.spyOn(apiClient, "get").mockResolvedValue({
    findings: [
      {
        location: "content",
        threat: "html_comment",
        pattern: "html_comment",
        excerpt: "<!-- reviewer note -->",
      },
    ],
    complete: true,
  });
  try {
    render(
      <NoteDetail
        note={note}
        onClose={vi.fn()}
        setActive={vi.fn()}
        remove={vi.fn()}
        update={vi.fn()}
      />,
    );
    expect(await screen.findByText("One passage matches an attack pattern")).toBeVisible();
    expect(get).toHaveBeenCalledWith("/memory/mine/note/scan");
    expect(screen.getByRole("button", { name: "Download" })).toBeEnabled();
  } finally {
    get.mockRestore();
  }
});
