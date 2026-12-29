import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChatInput } from "./chat-input";
import { MainChatContext } from "./main-chat-context";

/**
 * The composer opens a phone picker only through the user's attach action.
 * Selected files go through the same upload path as other attachments.
 */

const env = vi.hoisted(() => ({
  shell: { platform: "android", version: "0.1.0", window: "main", vibrancy: false } as unknown,
  sheet: vi.fn(async (): Promise<unknown> => null),
  upload: vi.fn(async (file: File) => ({
    id: `f-${file.name}`,
    filename: file.name,
    mime_type: "image/png",
    size: 3,
    file_type: "image",
    preview: null,
  })),
  report: vi.fn(),
  warning: vi.fn(),
}));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => env.shell }));
vi.mock("@/lib/mobile/attach", () => ({ openAttachSheet: env.sheet }));
vi.mock("@/lib/file-api", async (original) => ({
  ...(await original<typeof import("@/lib/file-api")>()),
  uploadFile: env.upload,
}));
vi.mock("@/lib/desktop/shell", async (original) => ({
  ...(await original<typeof import("@/lib/desktop/shell")>()),
  reportShellFailure: env.report,
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), info: vi.fn(), warning: env.warning } }));
vi.mock("@/hooks/use-mentionables", () => ({
  useMentionables: () => ({ items: [], isLoading: false, isError: false }),
}));

const photo = (name: string) => new File(["png"], name, { type: "image/png" });

async function openSheet() {
  await userEvent.click(screen.getAllByRole("button", { name: "Add to message" })[0]!);
  await userEvent.click(await screen.findByRole("menuitem", { name: /Attach/ }));
}

afterEach(() => vi.restoreAllMocks());

beforeEach(() => {
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:phone-preview");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  vi.clearAllMocks();
  env.shell = { platform: "android", version: "0.1.0", window: "main", vibrancy: false };
  env.sheet.mockImplementation(async () => null);
});

describe("ChatInput in the phone app", () => {
  it("sizes the context ring from the visible face inside the larger touch target", () => {
    render(
      <MainChatContext.Provider value>
        <ChatInput onSend={vi.fn()} primaryRing={<svg data-testid="ring" />} />
      </MainChatContext.Provider>,
    );
    expect(screen.getByTestId("ring").parentElement).toHaveClass("composer-action-face");
  });

  it("turns a ring round Stop while the answer is written", () => {
    render(
      <MainChatContext.Provider value>
        <ChatInput
          onSend={vi.fn()}
          onStop={vi.fn()}
          canStop
          primaryRing={<svg data-testid="ring" />}
        />
      </MainChatContext.Provider>,
    );
    expect(document.querySelector('[data-run-ring="running"]')?.parentElement).toHaveClass(
      "composer-action-face",
    );
    expect(screen.queryByTestId("ring")).toBeNull();
  });

  it("uploads what the attach sheet hands back, and names what it could not read", async () => {
    env.sheet.mockImplementation(async () => ({
      text: "",
      files: [photo("a.png"), photo("b.png")],
      refused: ["huge.mov"],
    }));
    render(<ChatInput onSend={vi.fn()} />);
    await openSheet();
    expect(env.sheet).toHaveBeenCalledWith("files");
    await waitFor(() => expect(env.upload).toHaveBeenCalledTimes(2));
    expect(env.warning).toHaveBeenCalledWith("Could not attach: huge.mov");
  });

  it("uploads nothing when the sheet is put away, and reports a sheet that failed", async () => {
    render(<ChatInput onSend={vi.fn()} />);
    const input = screen.getByRole("textbox");
    await userEvent.type(input, "Keep this draft");
    await openSheet();
    expect(screen.queryByRole("alert")).toBeNull();
    env.sheet.mockRejectedValueOnce(new Error("no activity"));
    await openSheet();
    await waitFor(() =>
      expect(env.report).toHaveBeenCalledWith("could not open the attach sheet", expect.any(Error)),
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn’t open the picker");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(env.sheet).toHaveBeenCalledTimes(3);
    expect(env.sheet).toHaveBeenLastCalledWith("files");
    expect(env.upload).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(input).toHaveTextContent("Keep this draft");
    env.sheet.mockRejectedValueOnce(new Error("denied"));
    await openSheet();
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(input).toHaveTextContent("Keep this draft");
  });

  it.each([
    ["Camera", "camera"],
    ["Photos", "photos"],
    ["Files", "files"],
  ])("retries the same %s tile without another source selection", async (label, source) => {
    env.sheet.mockRejectedValueOnce(new Error("denied"));
    render(<ChatInput onSend={vi.fn()} />);
    await userEvent.click(screen.getAllByRole("button", { name: "Add to message" })[1]!);
    await userEvent.click(await screen.findByRole("button", { name: label }));
    expect(env.sheet).toHaveBeenCalledExactlyOnceWith(source);
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(env.sheet).toHaveBeenCalledTimes(2);
    expect(env.sheet).toHaveBeenLastCalledWith(source);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("leaves all pickers closed on mount and when returning to the app", () => {
    render(<ChatInput onSend={vi.fn()} />);
    document.dispatchEvent(new Event("visibilitychange"));
    expect(env.sheet).not.toHaveBeenCalled();
    expect(env.upload).not.toHaveBeenCalled();
  });

  it("keeps the browser's own file picker outside the phone app", async () => {
    env.shell = null;
    render(<ChatInput onSend={vi.fn()} />);
    await openSheet();
    expect(env.sheet).not.toHaveBeenCalled();
  });
});
