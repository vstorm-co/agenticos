import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api-client";
import { ManualClaimButton, ManualNoteButton } from "./manual-memory";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

function show(element: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{element}</QueryClientProvider>);
}

it.each(["personal", "organization"] as const)(
  "creates a %s note in its own library",
  async (library) => {
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    try {
      show(<ManualNoteButton library={library} agents={[{ id: "agent", name: "Support" }]} />);
      const user = userEvent.setup();
      await user.click(screen.getByRole("button", { name: "addNote" }));
      expect(screen.getByRole("dialog", { name: "addNote" })).toHaveAccessibleDescription(library);
      await user.type(screen.getByLabelText("name"), "Handoff");
      await user.type(screen.getByLabelText("content"), "First paragraph");
      await user.click(screen.getByRole("button", { name: "save" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(post).toHaveBeenCalledWith(
        library === "personal" ? "/memory/mine" : "/memory/notes/shared",
        {
          name: "Handoff",
          content: "First paragraph",
          ...(library === "personal" ? { agent_id: "agent" } : {}),
        },
      );
    } finally {
      post.mockRestore();
    }
  },
);

it("edits a shared note with its revision and keeps the editor open after a failed save", async () => {
  const patch = vi
    .spyOn(apiClient, "patch")
    .mockRejectedValueOnce(new Error("Stale revision"))
    .mockResolvedValue({});
  try {
    show(
      <ManualNoteButton
        library="organization"
        note={{ id: "shared", name: "Handoff", content: "Before", updated_at: "revision" }}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "editSharedNote" }));
    expect(screen.getByRole("button", { name: "save" })).toBeDisabled();
    await user.clear(screen.getByLabelText("content"));
    await user.type(screen.getByLabelText("content"), "After");
    await user.click(screen.getByRole("button", { name: "save" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.getByLabelText("content")).toHaveValue("After");
    await user.click(screen.getByRole("button", { name: "save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(patch).toHaveBeenLastCalledWith("/memory/notes/shared/shared", {
      expected_updated_at: "revision",
      content: "After",
    });
  } finally {
    patch.mockRestore();
  }
});

it.each([
  { library: "personal", kind: "fact", type: "", value: undefined },
  { library: "organization", kind: "preference", type: "text", value: "email" },
  { library: "organization", kind: "decision", type: "number", value: 20 },
  { library: "personal", kind: "fact", type: "boolean", value: false },
] as const)("creates a $kind with value type $type", async ({ library, kind, type, value }) => {
  const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
  try {
    show(
      <ManualClaimButton
        library={library}
        objectId={library === "organization" ? "object" : undefined}
      />,
    );

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "addMemory" }));
    await user.type(screen.getByLabelText("rememberWhat"), "A reviewed entry");
    await user.click(screen.getByRole("radio", { name: `type.${kind}` }));
    await user.click(screen.getByText("moreDetails"));
    await user.type(screen.getByLabelText("memorySubject"), "Delivery");
    await user.selectOptions(screen.getByLabelText("valueType"), type);
    if (type === "boolean") {
      await user.selectOptions(screen.getByLabelText("typedValue"), "false");
    } else if (type !== "") {
      if (type === "number") expect(screen.getByRole("button", { name: "save" })).toBeDisabled();
      await user.type(screen.getByLabelText("typedValue"), String(value));
    }
    await user.click(screen.getByRole("button", { name: "save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(post).toHaveBeenCalledWith(
      `/memory/claims/${library === "personal" ? "mine" : "shared"}`,
      {
        statement: "A reviewed entry",
        kind,
        subject: "Delivery",
        object_id: library === "organization" ? "object" : undefined,
        value,
        effective_from: undefined,
      },
    );
  } finally {
    post.mockRestore();
  }
});

it("keeps a claim open on a rejected save and sends the chosen effective date", async () => {
  const post = vi.spyOn(apiClient, "post").mockRejectedValueOnce(new Error("Unavailable"));
  try {
    show(<ManualClaimButton library="personal" />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "addMemory" }));
    await user.type(screen.getByLabelText("rememberWhat"), " ");
    await user.click(screen.getByRole("button", { name: "save" }));
    expect(post).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("rememberWhat"));
    await user.type(screen.getByLabelText("rememberWhat"), "Owner changed");
    await user.click(screen.getByText("moreDetails"));
    fireEvent.change(screen.getByLabelText("effectiveFrom"), { target: { value: "2026-12-10" } });
    await user.click(screen.getByRole("button", { name: "save" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(post).toHaveBeenLastCalledWith("/memory/claims/mine", {
      statement: "Owner changed",
      kind: "fact",
      effective_from: "2026-12-10T00:00:00Z",
      object_id: undefined,
      subject: undefined,
      value: undefined,
    });
    await user.click(screen.getByRole("button", { name: "cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  } finally {
    post.mockRestore();
  }
});
