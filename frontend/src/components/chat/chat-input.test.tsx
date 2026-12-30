import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { RoomPreviewPreferences, RoomLinks } from "./room-link-preview";
import * as flight from "@/lib/send-motion";
import * as workspaceUpload from "@/lib/workspace-upload";
import { messageOf } from "./composer-editor";
import { MainChatContext } from "./main-chat-context";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import { ChatInput, type ComposerDictation } from "./chat-input";
import type { DictationState } from "@/hooks/use-dictation";
import { useChatStore } from "@/stores";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import type { FileUploadResponse } from "@/lib/file-api";
import { DEFAULT_PUBLIC_CONFIG } from "@/lib/public-config";

const state = vi.hoisted(() => ({
  upload:
    vi.fn<(file: File, agentId?: string | null, draft?: boolean) => Promise<FileUploadResponse>>(),
  info: vi.fn<(fileId: string) => Promise<FileUploadResponse>>(),
}));

vi.mock("@/lib/file-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/file-api")>()),
  uploadFile: (file: File, agentId?: string | null, draft?: boolean) =>
    state.upload(file, agentId, draft),
  getFileInfo: (fileId: string) => state.info(fileId),
  // Asked again at once rather than every two seconds, so a test sees the answer.
  READ_POLL_MS: 10,
}));

vi.mock("sonner", () => ({ toast: { error: vi.fn(), info: vi.fn() } }));
// The `@` menu's request; `chat-input.mentions.test.tsx` drives it.
vi.mock("@/hooks/use-mentionables", () => ({
  useMentionables: () => ({ items: [], isLoading: false, isError: false }),
}));

vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element
  default: (props: { src: string; alt: string }) => <img src={props.src} alt={props.alt} />,
}));

function uploaded(overrides: Partial<FileUploadResponse> = {}): FileUploadResponse {
  return {
    id: "f-1",
    filename: "pasted-2026-08-08.txt",
    mime_type: "text/plain",
    size: 50_000,
    file_type: "text",
    preview: "Traceback (most recent call last):",
    ...overrides,
  };
}

const LONG = "x".repeat(50_000);
const CHAT_MAX_UPLOAD_SIZE_MB = DEFAULT_PUBLIC_CONFIG.chatMaxUploadSizeMb;

afterEach(() => vi.restoreAllMocks());

beforeEach(() => {
  // jsdom Files cannot be read by Node's object-URL implementation.
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:pending-image");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  state.upload.mockReset();
  state.upload.mockResolvedValue(uploaded());
  state.info.mockReset();
  // The toast mock is module-level, so without this a refusal asserted in one
  // test is still recorded in the next one that asserts none.
  vi.mocked(toast.error).mockClear();
  vi.mocked(toast.info).mockClear();
});

describe("room composer", () => {
  it("shares video without an invented question, and with nobody to name", async () => {
    const sent = vi.fn();
    const clip = uploaded({
      filename: "demo.mp4",
      file_type: "video",
      mime_type: "video/mp4",
      preview: null,
    });
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue(clip);
    const { container } = render(<ChatInput onSend={sent} roomId="r" roomMentions />);
    const movie = new File(["data"], "demo.mp4", { type: "video/mp4" });
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    expect(input.accept).toContain(".mp4");
    pick(input, movie);
    await waitFor(() => expect(screen.getByText("demo.mp4")).toBeVisible());
    expect(upload).toHaveBeenCalledWith("/rooms/r/files", movie);
    fireEvent.submit(input.closest("form")!);
    expect(sent).toHaveBeenCalledWith("", ["f-1"], [clip], undefined);
  });
  it("inserts an emoji into the same editor as @ and keeps it in the submitted text", async () => {
    const sent = vi.fn();
    render(<ChatInput roomId="r" roomMentions onSend={sent} />);
    const box = screen.getByRole("textbox");
    await userEvent.type(box, "Done ");
    await userEvent.click(screen.getByRole("button", { name: "Insert emoji" }));
    await userEvent.click(await screen.findByRole("button", { name: /🎉/ }));
    expect(messageOf(box)).toBe("Done 🎉");
    fireEvent.submit(box.closest("form")!);
    expect(sent.mock.calls[0]?.[0]).toBe("Done 🎉");
  });
  it("draws a typed face, and gives the typing back on Backspace", async () => {
    render(<ChatInput roomId="r" roomMentions onSend={vi.fn()} />);
    const box = screen.getByRole("textbox");
    await userEvent.type(box, "Thanks :)");
    expect(messageOf(box)).toBe("Thanks 🙂");
    await userEvent.type(box, "{Backspace}");
    expect(messageOf(box)).toBe("Thanks :)");
    await userEvent.type(box, " ok");
    expect(messageOf(box)).toBe("Thanks :) ok");
  });
  it("leaves a typed face alone outside a room", async () => {
    render(<ChatInput onSend={vi.fn()} />);
    const box = screen.getByRole("textbox");
    await userEvent.type(box, "Thanks :)");
    expect(messageOf(box)).toBe("Thanks :)");
  });
  it("previews public links only on request, and keeps closed cards closed after send", async () => {
    const request = vi
      .spyOn(apiClient, "post")
      .mockResolvedValue({ title: "Release notes", description: "Highlights" });
    const link = "https://example.org/release-notes#section";
    const view = (draft: boolean) => (
      <RoomPreviewPreferences scope="user/room">
        <RoomLinks
          roomId="r"
          text={link + " " + link + " https://name:secret@example.com/path javascript:1"}
          draft={draft}
        />
      </RoomPreviewPreferences>
    );
    const { rerender } = render(view(true));
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByRole("link")).toHaveAttribute("href", link);
    expect(request).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Show link preview" }));
    expect(request).toHaveBeenCalledWith("/rooms/r/link-preview", {
      url: "https://example.org/release-notes",
    });
    expect(await screen.findByText("Highlights")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Hide link preview" }));
    rerender(view(false));
    expect(screen.queryByRole("group", { name: "Link preview" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Show link preview/ }));
    expect(screen.getByRole("link")).toHaveAttribute("href", link);
  });
});

describe("ChatInput replying", () => {
  it("dismisses a touch keyboard on cancel and keeps the unsent draft", async () => {
    const desk = window.matchMedia("");
    const media = vi.spyOn(window, "matchMedia").mockImplementation((query) => ({
      ...desk,
      media: query,
      matches: query === "(pointer: coarse)",
    }));
    try {
      act(() =>
        useChatStore.getState().setReplyTo({ messageId: "m", role: "assistant", excerpt: "Plan" }),
      );
      render(<ChatInput onSend={vi.fn()} />);
      const editor = screen.getByRole("textbox");
      await userEvent.type(editor, "Draft");
      expect(editor).toHaveFocus();
      fireEvent.click(screen.getByRole("button", { name: "Don't reply" }));
      expect(editor).not.toHaveFocus();
      expect(messageOf(editor)).toBe("Draft");
      expect(useChatStore.getState().replyTo).toBeNull();
    } finally {
      media.mockRestore();
    }
  });

  it("says what the next turn answers, and lets it be taken back", async () => {
    act(() =>
      useChatStore
        .getState()
        .setReplyTo({ messageId: "m-2", role: "assistant", excerpt: "Plan: A, B" }),
    );
    render(<ChatInput onSend={vi.fn()} />);
    expect(screen.getByText("The agent")).toBeInTheDocument();
    expect(screen.getByText("Plan: A, B")).toBeInTheDocument();
    // Ready to type the answer.
    expect(screen.getByRole("textbox")).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Don't reply" }));
    expect(useChatStore.getState().replyTo).toBeNull();
    expect(screen.queryByText("Plan: A, B")).toBeNull();
  });
});

it("dismisses the reply with Escape without losing the draft", async () => {
  act(() =>
    useChatStore
      .getState()
      .setReplyTo({ messageId: "quoted", role: "assistant", excerpt: "Original message" }),
  );
  render(<ChatInput onSend={vi.fn()} />);
  const editor = screen.getByRole("textbox");
  await userEvent.type(editor, "Keep this draft");
  await userEvent.keyboard("{Escape}");
  expect(useChatStore.getState().replyTo).toBeNull();
  expect(editor).toHaveTextContent("Keep this draft");
  expect(editor).toHaveFocus();
});

it("returns focus to the draft after cancelling a reply", async () => {
  act(() =>
    useChatStore
      .getState()
      .setReplyTo({ messageId: "quoted", role: "assistant", excerpt: "Original message" }),
  );
  render(<ChatInput onSend={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Don't reply" }));
  expect(screen.getByRole("textbox")).toHaveFocus();
});

describe("ChatInput typing", () => {
  it("says the person is writing when they type words, not when they clear the box", async () => {
    const onTyping = vi.fn();
    render(<ChatInput onSend={vi.fn()} onTyping={onTyping} />);

    await userEvent.type(screen.getByRole("textbox"), "hi");
    expect(onTyping).toHaveBeenCalledTimes(2);

    await userEvent.clear(screen.getByRole("textbox"));
    expect(onTyping).toHaveBeenCalledTimes(2);
  });

  it("says when the box holds words of the person's own, and when it no longer does", async () => {
    // What hides the latest answer's next steps from the composer (#2301).
    const onDraftChange = vi.fn();
    render(<ChatInput onSend={vi.fn()} onDraftChange={onDraftChange} />);
    expect(onDraftChange).toHaveBeenLastCalledWith(false);

    await userEvent.type(screen.getByRole("textbox"), "hi");
    expect(onDraftChange).toHaveBeenLastCalledWith(true);

    await userEvent.clear(screen.getByRole("textbox"));
    expect(onDraftChange).toHaveBeenLastCalledWith(false);
  });
});

describe("ChatInput offline", () => {
  it("says it is reconnecting where it would ask for a message (#2301)", () => {
    render(<ChatInput onSend={vi.fn()} offline disabled />);

    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
  });
});

describe("ChatInput idle slot", () => {
  it("offers the call in Send's place until there is something to send (#2301)", async () => {
    render(
      <ChatInput
        onSend={vi.fn()}
        idleSlot={
          <button type="button" aria-label="Start a call">
            call
          </button>
        }
      />,
    );
    expect(screen.getByRole("button", { name: "Start a call" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();

    await userEvent.type(screen.getByRole("textbox"), "hi");

    expect(screen.getByRole("button", { name: "Send message" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start a call" })).toBeNull();
  });
});

describe("ChatInput that takes words alone (#3902)", () => {
  it("keeps a long paste as text and uploads nothing", async () => {
    render(<ChatInput onSend={vi.fn()} textOnly />);
    const box = screen.getByRole("textbox");

    await userEvent.click(box);
    await userEvent.paste(LONG);

    expect(messageOf(box)).toBe(LONG);
    expect(state.upload).not.toHaveBeenCalled();
  });

  it("does not take a file handed to it from outside", async () => {
    const file = new File(["a"], "notes.txt", { type: "text/plain" });
    render(<ChatInput onSend={vi.fn()} textOnly incoming={{ id: 1, files: [file] }} />);

    await act(async () => {});
    expect(state.upload).not.toHaveBeenCalled();
    expect(screen.queryByText("notes.txt")).toBeNull();
  });

  it("takes no file dropped on the page, where sending it would lose it", async () => {
    render(<ChatInput onSend={vi.fn()} textOnly />);
    const file = new File(["a"], "notes.txt", { type: "text/plain" });
    const drop = new Event("drop", { bubbles: true, cancelable: true });
    Object.defineProperty(drop, "dataTransfer", { value: { types: ["Files"], files: [file] } });

    await act(async () => void window.dispatchEvent(drop));

    expect(state.upload).not.toHaveBeenCalled();
    expect(screen.queryByText("notes.txt")).toBeNull();
  });

  const legal = [{ kind: "participant" as const, id: "a-legal", name: "Legal", slug: "legal" }];

  it("offers a room's agents once an @ is typed, with no button for it", async () => {
    const onSend = vi.fn();
    render(
      <ChatInput onSend={onSend} agentId="agent-1" textOnly roomMentions participants={legal} />,
    );
    const box = screen.getByRole("textbox");

    expect(screen.queryByRole("button", { name: "Mention someone" })).toBeNull();
    await userEvent.type(box, "ask @");

    expect(messageOf(box)).toBe("ask @");
    expect(await screen.findByRole("option", { name: /Legal/ })).toBeVisible();
    await userEvent.keyboard("{Enter}");
    expect(messageOf(box)).toBe("ask @Legal ");
  });

  it("starts an @ when it is asked from outside", async () => {
    const { rerender } = render(
      <ChatInput onSend={vi.fn()} agentId="agent-1" textOnly participants={legal} />,
    );

    rerender(
      <ChatInput
        onSend={vi.fn()}
        agentId="agent-1"
        textOnly
        participants={legal}
        mentionRequest={1}
      />,
    );

    expect(messageOf(screen.getByRole("textbox"))).toBe("@");
    expect(await screen.findByRole("option", { name: /Legal/ })).toBeVisible();
  });
});

describe("ChatInput paste", () => {
  it("turns a long paste into an attachment and leaves the composer empty", async () => {
    // The point of the whole feature: the question somebody is about to type has
    // to still fit on the screen after they paste the thing it is about.
    render(<ChatInput onSend={vi.fn()} />);
    const box = screen.getByRole("textbox");

    await userEvent.click(box);
    await userEvent.paste(LONG);

    expect(await screen.findByText("pasted-2026-08-08.txt")).toBeVisible();
    expect(screen.getByText("Pasted · 48.8 KB")).toBeVisible();
    expect(messageOf(box)).toBe("");
  });

  it("uploads the paste as a text file, which is what the agent can then read", async () => {
    render(<ChatInput onSend={vi.fn()} />);

    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.paste(LONG);

    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    const file = state.upload.mock.calls[0]![0];
    expect(file.type).toBe("text/plain");
    expect(file.name).toMatch(/^pasted-\d{4}-\d{2}-\d{2}\.txt$/);
    expect(await file.text()).toBe(LONG);
  });

  it("attaches a pasted picture, which Ctrl+V used to drop", async () => {
    state.upload.mockResolvedValue(
      uploaded({ filename: "image.png", mime_type: "image/png", file_type: "image", size: 4 }),
    );
    render(<ChatInput onSend={vi.fn()} />);
    const box = screen.getByRole("textbox");
    const picture = new File([new Uint8Array([137, 80, 78, 71])], "image.png", {
      type: "image/png",
    });

    await userEvent.click(box);
    await userEvent.paste({
      files: [picture],
      items: [],
      getData: () => "",
      types: ["Files"],
    } as unknown as DataTransfer);

    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    expect(state.upload.mock.calls[0]![0]).toBe(picture);
    expect(messageOf(box)).toBe("");
  });

  it("uploads for the draft in the Builder's test panel, which runs the draft", async () => {
    render(<ChatInput onSend={vi.fn()} agentId="agent-1" mentionsFromDraft />);

    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.paste(LONG);

    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    expect(state.upload.mock.calls[0]!.slice(1)).toEqual(["agent-1", true]);
  });

  it("uploads for an agent brought in with @, which answers and reads the file", async () => {
    // Its published reader, not the draft's, and not the picked agent's (Codex on #3991).
    render(
      <ChatInput
        onSend={vi.fn()}
        agentId="agent-1"
        mentionsFromDraft
        participants={[{ kind: "participant", id: "a-legal", name: "Legal", slug: "legal" }]}
      />,
    );
    const box = screen.getByRole("textbox");

    await userEvent.type(box, "@");
    await userEvent.keyboard("{Enter}");
    await userEvent.paste(LONG);

    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    expect(state.upload.mock.calls[0]!.slice(1)).toEqual(["a-legal", false]);
  });

  it("leaves a short paste alone - somebody who pastes a paragraph meant to send it", async () => {
    render(<ChatInput onSend={vi.fn()} />);
    const box = screen.getByRole("textbox");

    await userEvent.click(box);
    await userEvent.paste("what does this error mean?");

    expect(messageOf(box)).toBe("what does this error mean?");
    expect(state.upload).not.toHaveBeenCalled();
  });

  it("sends the attachment with the question typed beside it", async () => {
    const onSend = vi.fn();
    render(<ChatInput onSend={onSend} />);
    const box = screen.getByRole("textbox");

    await userEvent.click(box);
    await userEvent.paste(LONG);
    await screen.findByText("pasted-2026-08-08.txt");
    await userEvent.type(box, "why does this fail?");
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));

    expect(onSend).toHaveBeenCalledWith("why does this fail?", ["f-1"], [uploaded()], undefined);
  });

  it("sends a paste on its own as the request, not as a file to analyse", async () => {
    const onSend = vi.fn();
    render(<ChatInput onSend={onSend} />);

    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.paste(LONG);
    await screen.findByText("pasted-2026-08-08.txt");
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));

    expect(onSend).toHaveBeenCalledWith(
      "The pasted text is my request - do what it asks.",
      ["f-1"],
      [uploaded()],
      undefined,
    );
  });
});

/**
 * A `FileList` that empties *in place* when the input is reset, as Blink's does.
 *
 * This is the one browser behaviour this suite cannot get from jsdom, and the
 * reason the picker shipped broken with every test here green: jsdom hands the
 * input a fresh list on reset, so a handler that captures `input.files` and
 * *then* sets `input.value = ""` still sees a populated list under test and an
 * empty one in Chrome, Edge and Safari. Modelled rather than trusted.
 */
function blinkFileList(...files: File[]): FileList {
  const list = {
    length: files.length,
    item: (index: number): File | null => files[index] ?? null,
    clear(): void {
      this.length = 0;
    },
    *[Symbol.iterator](): Generator<File> {
      for (let index = 0; index < this.length; index++) yield files[index]!;
    },
  };
  files.forEach((file, index) => Object.defineProperty(list, index, { value: file }));
  // A test double for a host object with no constructor reachable from script.
  return list as unknown as FileList;
}

/** Wire `input.value = ""` to clear `input.files` in place, the way a browser does. */
function pick(input: HTMLInputElement, ...files: File[]): void {
  const list = blinkFileList(...files);
  Object.defineProperty(input, "files", { configurable: true, get: () => list });
  Object.defineProperty(input, "value", {
    configurable: true,
    get: () => "",
    set: () => (list as unknown as { clear: () => void }).clear(),
  });
  fireEvent.change(input);
}

describe("ChatInput attachments", () => {
  it("uploads a file picked through the paperclip, having copied it before resetting the input", async () => {
    // The picker was dead on every real browser: the handler kept the input's
    // own live `FileList`, reset the input - which empties that same object -
    // and only then read it, so `Array.from` saw nothing and the upload
    // returned at its empty guard. No card, no toast, no request, nothing in
    // either service's logs. Drag-and-drop and paste were unaffected, because
    // neither goes through the input.
    state.upload.mockResolvedValue(uploaded({ filename: "notes.txt", size: 2 }));
    const { container } = render(<ChatInput onSend={vi.fn()} />);

    pick(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["hi"], "notes.txt", { type: "text/plain" }),
    );

    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    expect(state.upload.mock.calls[0]![0].name).toBe("notes.txt");
    expect(await screen.findByText("notes.txt")).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("shows a card per queued file while it uploads, not one box beside the finished ones", async () => {
    let answer: (file: FileUploadResponse) => void = () => {};
    state.upload.mockImplementation(
      () => new Promise<FileUploadResponse>((resolve) => (answer = resolve)),
    );
    const { container } = render(<ChatInput onSend={vi.fn()} />);

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["column,value"], "data.csv", { type: "text/csv" }),
    );

    expect(await screen.findByText("data.csv")).toBeVisible();
    expect(screen.getByText("Uploading · 12 B")).toBeVisible();

    answer(uploaded({ filename: "data.csv", size: 12, preview: "column,value" }));

    expect(await screen.findByText("CSV · 12 B")).toBeVisible();
    expect(screen.queryByText(/Uploading/)).toBeNull();
  });

  it("holds Send while a document parser reads the file, and says so on its chip", async () => {
    const pdf = uploaded({
      id: "f-pdf",
      filename: "contract.pdf",
      mime_type: "application/pdf",
      file_type: "pdf",
      preview: null,
      read_status: "pending",
    });
    state.upload.mockResolvedValueOnce(pdf);
    const parsed = Promise.withResolvers<FileUploadResponse>();
    state.info.mockResolvedValueOnce(pdf).mockReturnValue(parsed.promise);
    const { container } = render(<ChatInput onSend={vi.fn()} agentId="agent-1" />);

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["%PDF"], "contract.pdf", { type: "application/pdf" }),
    );

    // Queried inside the wait: a node held across Testing Library's async gap is
    // not proof of what the composer shows when the assertion runs.
    await waitFor(() => expect(screen.getByText("Reading…")).toBeVisible());
    await waitFor(() => expect(state.info).toHaveBeenCalledTimes(2));
    expect(screen.getByText("Reading…")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Waiting for attachments to be read" }),
    ).toBeDisabled();
    // The agent decides which reader reads it.
    expect(state.upload).toHaveBeenCalledWith(expect.any(File), "agent-1", false);

    parsed.resolve({ ...pdf, read_status: "ready", preview: "# Contract" });
    await waitFor(() => expect(screen.queryByText("Reading…")).toBeNull());
    expect(screen.getByRole("button", { name: "Send message" })).toBeEnabled();
    expect(screen.getByText("PDF · 48.8 KB")).toBeVisible();
    expect(state.info).toHaveBeenCalledWith("f-pdf");
  });

  it("keeps a slow poll alive while another upload completes and retries a missed read", async () => {
    const first = uploaded({ id: "first", filename: "first.pdf", read_status: "pending" });
    const second = uploaded({ id: "second", filename: "second.pdf", read_status: "pending" });
    state.upload.mockResolvedValueOnce(first).mockResolvedValueOnce(second);
    const slow = Promise.withResolvers<FileUploadResponse>();
    state.info.mockImplementation((id) => {
      if (id === first.id) return slow.promise;
      if (state.info.mock.calls.length === 2) return Promise.reject(new Error("offline"));
      return Promise.resolve({ ...second, read_status: "failed" });
    });
    const { container } = render(<ChatInput onSend={vi.fn()} />);
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    await userEvent.upload(input, new File(["a"], first.filename, { type: "application/pdf" }));
    await waitFor(() => expect(state.info).toHaveBeenCalledWith(first.id));
    await userEvent.upload(input, new File(["b"], second.filename, { type: "application/pdf" }));
    expect(await screen.findByText("Could not be read")).toBeVisible();
    expect(screen.getByText("Reading…")).toBeVisible();
    expect(state.info.mock.calls.map(([id]) => id)).toEqual(["first", "second", "second"]);
    slow.resolve({ ...first, read_status: "ready" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Send message" })).toBeEnabled());
  });

  it("checks straight away on reconnect and stops checking a removed file", async () => {
    const file = uploaded({ filename: "brief.pdf", read_status: "pending" });
    state.upload.mockResolvedValueOnce(file);
    const slow = Promise.withResolvers<FileUploadResponse>();
    state.info.mockResolvedValueOnce(file).mockReturnValue(slow.promise);
    const { container } = render(<ChatInput onSend={vi.fn()} />);
    await act(async () => {
      pick(
        container.querySelector<HTMLInputElement>('input[type="file"]')!,
        new File(["a"], file.filename, { type: "application/pdf" }),
      );
    });
    expect(state.info).toHaveBeenCalledTimes(1);
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    fireEvent(document, new Event("visibilitychange"));
    expect(state.info).toHaveBeenCalledTimes(1);
    hidden.mockRestore();
    fireEvent(document, new Event("visibilitychange"));
    // The online event often follows tab activation before the first response.
    fireEvent(window, new Event("online"));
    expect(state.info).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("button", { name: /remove.*brief.pdf/i }));
    await act(async () => slow.resolve(file));
    fireEvent(window, new Event("online"));
    expect(state.info).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("Reading…")).toBeNull();
  });

  it("says a file the parser could not read failed, with the reason on hover", async () => {
    state.upload.mockResolvedValueOnce(
      uploaded({
        filename: "scan.pdf",
        mime_type: "application/pdf",
        file_type: "pdf",
        read_status: "failed",
        read_error: "The parser refused the file: encrypted.",
      }),
    );
    const { container } = render(<ChatInput onSend={vi.fn()} />);

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["%PDF"], "scan.pdf", { type: "application/pdf" }),
    );

    const status = await screen.findByText("Could not be read");
    expect(status.closest("[title]")).toHaveAttribute(
      "title",
      "The parser refused the file: encrypted.",
    );
    // A failed read is still sent: the agent is told the text could not be read.
    expect(screen.getByRole("button", { name: "Send message" })).toBeEnabled();
    expect(state.info).not.toHaveBeenCalled();
  });

  it("keeps twenty attachments on one scrolling row", async () => {
    // #927. They were a wrapping grid of 224px tiles: six files were two rows and
    // twenty were seven, about 850px of composer, with the message box below the
    // fold. This assertion fails if somebody restores the wrap.
    const { container } = render(<ChatInput onSend={vi.fn()} />);
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;

    for (let n = 0; n < 20; n++) {
      state.upload.mockResolvedValueOnce(uploaded({ filename: `report-${n}.csv`, size: 12 }));
    }
    await userEvent.upload(
      input,
      Array.from(
        { length: 20 },
        (_, n) => new File(["a,b"], `report-${n}.csv`, { type: "text/csv" }),
      ),
    );

    expect(await screen.findByText("report-19.csv")).toBeVisible();
    expect(screen.getByText("20 files")).toBeVisible();

    const row = screen.getByText("report-19.csv").closest(".overflow-x-auto");

    expect(row).not.toBeNull();
    expect(row!.className).not.toMatch(/flex-wrap/);
  });

  it("removes an attachment without needing a hover first", async () => {
    const onSend = vi.fn();
    render(<ChatInput onSend={onSend} />);

    await userEvent.click(screen.getByRole("textbox"));
    await userEvent.paste(LONG);

    await userEvent.click(
      await screen.findByRole("button", { name: "Remove pasted-2026-08-08.txt" }),
    );

    expect(screen.queryByText("pasted-2026-08-08.txt")).toBeNull();
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
  });
  it("sends a large file to the attached chat container and puts only the path in the composer", async () => {
    const send = vi.fn();
    const file = new File([], "archive.bin");
    Object.defineProperty(file, "size", { value: 3 * 1024 ** 3 });
    const { container } = render(<ChatInput onSend={send} containerConversationId="chat" />);
    const uploader = vi
      .spyOn(workspaceUpload, "uploadWorkspaceFile")
      .mockImplementation(async (url, _file, path, progress) => {
        expect(url).toBe("/conversations/chat/workspace/parts");
        expect(path).toBe(file.name);
        progress.onPercent(40);
        return "uploads/ref_archive.bin";
      });
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type="file"]')!, file);
    await waitFor(() =>
      expect(messageOf(screen.getByRole("textbox"))).toContain("uploads/ref_archive.bin"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(send.mock.calls[0]?.[0]).toBe('"uploads/ref_archive.bin"');
    expect(state.upload).not.toHaveBeenCalled();
    uploader.mockRestore();
  });

  it("keeps a large file out of a shared project when sharing is declined", async () => {
    const consent = vi.spyOn(window, "confirm").mockReturnValue(false);
    const file = new File([], "private.bin");
    Object.defineProperty(file, "size", { value: 3 * 1024 ** 3 });
    const { container } = render(<ChatInput onSend={vi.fn()} containerProjectId="project" />);
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type="file"]')!, file);
    expect(consent).toHaveBeenCalledOnce();
    expect(state.upload).not.toHaveBeenCalled();
    expect(messageOf(screen.getByRole("textbox"))).toBe("");
    consent.mockRestore();
  });

  it("refuses a file over the chat ceiling without uploading it", async () => {
    // #498. The composer checked against a default of 50MB while the server
    // refused at 10, so a 20MB file passed here, was read, was sent in full and
    // came back refused by a number no configuration held. The client's ceiling
    // is the chat surface's own now, not the knowledge base's.
    const { container } = render(<ChatInput onSend={vi.fn()} />);

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File([new Uint8Array(CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1)], "export.csv", {
        type: "text/csv",
      }),
    );

    expect(toast.error).toHaveBeenCalledWith(
      `export.csv: File too large. Maximum ${CHAT_MAX_UPLOAD_SIZE_MB}MB.`,
    );
    expect(state.upload).not.toHaveBeenCalled();
    expect(screen.queryByText("export.csv")).toBeNull();
  });

  it("accepts a file at the ceiling, so the boundary is not off by one", async () => {
    const atLimit = CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024;
    state.upload.mockResolvedValue(uploaded({ filename: "atlimit.csv", size: atLimit }));
    const { container } = render(<ChatInput onSend={vi.fn()} />);

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File([new Uint8Array(atLimit)], "atlimit.csv", { type: "text/csv" }),
    );

    expect(await screen.findByText("atlimit.csv")).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("takes the ceiling from the deployment, not from the build (#1544)", async () => {
    // One published image serves every deployment, so the number the composer
    // refuses at is the running server's `CHAT_MAX_UPLOAD_SIZE_MB`, handed down
    // through the public-config context rather than inlined at build time.
    const { container } = render(
      <PublicConfigProvider config={{ ...DEFAULT_PUBLIC_CONFIG, chatMaxUploadSizeMb: 1 }}>
        <ChatInput onSend={vi.fn()} />
      </PublicConfigProvider>,
    );

    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File([new Uint8Array(1024 * 1024 + 1)], "export.csv", { type: "text/csv" }),
    );

    expect(toast.error).toHaveBeenCalledWith("export.csv: File too large. Maximum 1MB.");
    expect(state.upload).not.toHaveBeenCalled();
  });

  it("attaches files handed in from outside once per hand-off, as if picked", async () => {
    // The AI Architect's screenshot of the page arrives this way (#2063).
    const shot = new File(["png"], "screenshot.png", { type: "image/png" });
    const { rerender } = render(<ChatInput onSend={vi.fn()} incoming={{ id: 1, files: [shot] }} />);
    await waitFor(() => expect(state.upload).toHaveBeenCalledWith(shot, null, false));

    rerender(<ChatInput onSend={vi.fn()} incoming={{ id: 1, files: [shot] }} />);
    rerender(<ChatInput onSend={vi.fn()} incoming={{ id: 2, files: [shot] }} />);

    await waitFor(() => expect(state.upload).toHaveBeenCalledTimes(2));
  });

  it("takes a hand-off once, though another chat opens another composer", async () => {
    const shot = new File(["png"], "browser-comment.png", { type: "image/png" });
    const incoming = { id: 1, files: [shot], text: "This button" };
    const { unmount } = render(<ChatInput onSend={vi.fn()} incoming={incoming} />);
    await waitFor(() => expect(state.upload).toHaveBeenCalledOnce());
    unmount();

    render(<ChatInput onSend={vi.fn()} incoming={incoming} />);
    await act(async () => {});
    expect(state.upload).toHaveBeenCalledOnce();
    expect(messageOf(screen.getByRole("textbox"))).toBe("");
  });

  it("writes words handed in after what is already typed", async () => {
    // A comment pointed at the browser's page arrives with its note.
    const shot = new File(["png"], "browser-comment.png", { type: "image/png" });
    const { rerender } = render(<ChatInput onSend={vi.fn()} />);
    await userEvent.type(screen.getByRole("textbox"), "Two things.");

    rerender(
      <ChatInput onSend={vi.fn()} incoming={{ id: 1, files: [shot], text: "This button" }} />,
    );

    await waitFor(() =>
      expect(messageOf(screen.getByRole("textbox"))).toBe("Two things.\nThis button"),
    );
    rerender(<ChatInput onSend={vi.fn()} incoming={{ id: 2, files: [shot], text: "And this" }} />);
    await waitFor(() =>
      expect(messageOf(screen.getByRole("textbox"))).toBe("Two things.\nThis button\nAnd this"),
    );
  });

  it("starts the message with words handed in to an empty box", async () => {
    render(<ChatInput onSend={vi.fn()} incoming={{ id: 1, files: [], text: "This button" }} />);

    await waitFor(() => expect(messageOf(screen.getByRole("textbox"))).toBe("This button"));
  });

  it("sends on Enter at a desk, and starts a new line on a touch keyboard", async () => {
    // A phone's keyboard has no Shift to hold for a line break, and the send
    // button is a thumb away (#2066).
    const onSend = vi.fn();
    const { unmount } = render(<ChatInput onSend={onSend} />);
    const box = screen.getByRole("textbox");
    expect(box).toHaveAttribute("enterkeyhint", "send");
    await userEvent.type(box, "hi{Enter}");
    expect(onSend).toHaveBeenCalledOnce();
    unmount();

    const desk = window.matchMedia("");
    const media = vi.spyOn(window, "matchMedia").mockImplementation((query) => ({
      ...desk,
      media: query,
      matches: query === "(pointer: coarse)",
    }));
    try {
      onSend.mockClear();
      render(<ChatInput onSend={onSend} />);
      const touch = screen.getByRole("textbox");
      expect(touch).toHaveAttribute("enterkeyhint", "enter");
      await userEvent.type(touch, "one{Enter}two");
      expect(onSend).not.toHaveBeenCalled();
      expect(messageOf(touch)).toBe("one\ntwo");
    } finally {
      media.mockRestore();
    }
  });

  it("offers no regenerating in a room, where the last question may be another's", async () => {
    const context = { clearChat: vi.fn(), openSettings: vi.fn() };
    render(<ChatInput onSend={vi.fn()} slashContext={context} />);
    await userEvent.type(screen.getByRole("textbox"), "/");
    expect(await screen.findByText("/settings")).toBeVisible();
    expect(screen.queryByText("/regen")).toBeNull();
  });

  it("offers no Commands row, and Voice input only where Send holds the microphone's place", async () => {
    const context = { clearChat: vi.fn(), regenerateLast: vi.fn(), openSettings: vi.fn() };
    render(<ChatInput onSend={vi.fn()} slashContext={context} />);

    await userEvent.click(screen.getAllByRole("button", { name: "Add to message" })[0]!);
    expect(await screen.findByRole("menuitem", { name: /Attach file/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /Commands/ })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: /Voice input/ })).toBeNull();
    await userEvent.keyboard("{Escape}");

    await userEvent.type(screen.getByRole("textbox"), "draft");
    await userEvent.click(screen.getAllByRole("button", { name: "Add to message" })[0]!);
    expect(await screen.findByRole("menuitem", { name: /Voice input/ })).toBeInTheDocument();
  });
});

function dictationState(overrides: Partial<DictationState> = {}): DictationState {
  return {
    phase: "idle",
    elapsed: 0,
    remaining: null,
    silent: false,
    meter: { read: () => 0, subscribe: () => () => {} },
    reason: null,
    canRetry: false,
    retryAfter: null,
    transcript: null,
    upload: null,
    stoppedAtLimit: false,
    inserted: false,
    ...overrides,
  };
}

/** The page's half of server dictation: plain state, and actions to watch. */
function serverDictation(
  overrides: Partial<Omit<ComposerDictation, "state">> = {},
  state: Partial<DictationState> = {},
): ComposerDictation {
  return {
    engine: "server",
    state: dictationState(state),
    actions: {
      start: vi.fn(async () => {}),
      stop: vi.fn(),
      cancel: vi.fn(),
      retry: vi.fn(),
      dismiss: vi.fn(),
      dismissInserted: vi.fn(),
    },
    ...overrides,
  };
}

/** The same dictation, a step further on. */
function moved(dictation: ComposerDictation, state: Partial<DictationState>): ComposerDictation {
  return { ...dictation, state: { ...dictation.state, ...state } };
}

/**
 * Start dictating the way a person would: the microphone on an empty box, or -
 * once Send has taken its place - Voice input in the `+`.
 */
async function pressDictate(): Promise<void> {
  const mic = screen.queryByRole("button", { name: "Voice input" });
  if (mic) {
    await userEvent.click(mic);
    return;
  }
  await userEvent.click(screen.getAllByRole("button", { name: "Add to message" })[0]!);
  await userEvent.click(await screen.findByRole("menuitem", { name: /Voice input/ }));
}

/** Put the selection `from`-`to` characters into the editor's text. */
function select(box: HTMLElement, from: number, to = from): void {
  const text = box.firstChild!;
  const range = document.createRange();
  range.setStart(text, from);
  range.setEnd(text, to);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
}

/** Where the caret is in the editor's text. */
function caretOf(box: HTMLElement): number {
  const selection = window.getSelection()!;
  const range = document.createRange();
  range.setStart(box, 0);
  range.setEnd(selection.focusNode!, selection.focusOffset);
  return range.toString().length;
}

describe("ChatInput dictation engines", () => {
  it("keeps the browser's own speech recognition for the browser engine", async () => {
    render(<ChatInput onSend={vi.fn()} dictation={serverDictation({ engine: "browser" })} />);

    await pressDictate();

    // jsdom has no Web Speech API: the browser engine's own refusal, unchanged.
    expect(toast.info).toHaveBeenCalledWith(
      "Voice input is only supported in Chrome. Use Chrome for speech-to-text.",
    );
  });

  it("starts recording on the server engine from the microphone", async () => {
    const dictation = serverDictation();
    render(<ChatInput onSend={vi.fn()} dictation={dictation} />);

    await pressDictate();

    expect(dictation.actions.start).toHaveBeenCalledOnce();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it("starts recording once when a shortcut asks, and only on the server engine", () => {
    const dictation = serverDictation();
    const started = vi.fn();
    const { rerender } = render(
      <ChatInput onSend={vi.fn()} dictation={dictation} dictateNow onDictateStarted={started} />,
    );
    rerender(
      <ChatInput onSend={vi.fn()} dictation={dictation} dictateNow onDictateStarted={started} />,
    );
    expect(dictation.actions.start).toHaveBeenCalledOnce();
    expect(started).toHaveBeenCalledOnce();

    const browser = serverDictation({ engine: "browser" });
    const taken = vi.fn();
    render(<ChatInput onSend={vi.fn()} dictation={browser} dictateNow onDictateStarted={taken} />);
    expect(taken).toHaveBeenCalledOnce();
    expect(browser.actions.start).not.toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it("shows the microphone beside Send whichever engine dictates", async () => {
    const dictation = serverDictation();
    const { rerender } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);

    await userEvent.click(screen.getByRole("button", { name: "Voice input" }));
    expect(dictation.actions.start).toHaveBeenCalledOnce();

    rerender(<ChatInput onSend={vi.fn()} dictation={serverDictation({ engine: "browser" })} />);
    await userEvent.click(screen.getByRole("button", { name: "Voice input" }));
    expect(toast.info).toHaveBeenCalledWith(
      "Voice input is only supported in Chrome. Use Chrome for speech-to-text.",
    );
  });
});

describe("ChatInput listening in the browser", () => {
  it("hands the page one stop for a recognition, however often the microphone object changes", async () => {
    class FakeRecognition {
      start = vi.fn();
      stop = vi.fn();
    }
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    // `useMicrophone` answers a new object on every render, and so does this.
    const micOf = () => ({
      stream: null,
      state: "idle" as const,
      error: null,
      supported: true,
      start: vi.fn(async () => null),
      stop: vi.fn(),
    });
    const onListeningChange = vi.fn();
    const draw = () => (
      <ChatInput
        onSend={vi.fn()}
        dictation={serverDictation({ engine: "browser" })}
        mic={micOf()}
        onListeningChange={onListeningChange}
      />
    );
    const { rerender } = render(draw());
    await userEvent.click(screen.getByRole("button", { name: "Voice input" }));
    for (let i = 0; i < 5; i += 1) rerender(draw());

    const stops = onListeningChange.mock.calls.map(([stop]) => stop).filter(Boolean);
    expect(new Set(stops).size).toBe(1);
    vi.unstubAllGlobals();
  });
});

describe("ChatInput when the browser's recognition fails", () => {
  function failingWith(error: string) {
    return class FailingRecognition {
      onerror: ((event: { error: string }) => void) | null = null;
      start = vi.fn(() => this.onerror?.({ error }));
      stop = vi.fn();
    };
  }

  async function dictateAndFail(error: string, { secure = true } = {}) {
    vi.stubGlobal("SpeechRecognition", failingWith(error));
    vi.stubGlobal("isSecureContext", secure);
    render(<ChatInput onSend={vi.fn()} dictation={serverDictation({ engine: "browser" })} />);
    await userEvent.click(screen.getByRole("button", { name: "Voice input" }));
    vi.unstubAllGlobals();
  }

  it.each([
    [
      "not-allowed",
      "Microphone blocked for this site",
      "Click the icon left of the address bar, set Microphone to Allow, then try again.",
    ],
    [
      "audio-capture",
      "No microphone found",
      "Connect a microphone, or check that your system lets the browser use it, then try again.",
    ],
    [
      "service-not-allowed",
      "Your browser's speech recognition isn't available",
      "This agent has no speech-to-text provider for dictation, so the browser transcribes, and its service refused. Ask an organization admin to set up Dictation for this agent, or try another browser.",
    ],
    [
      "network",
      "Couldn't reach the speech service",
      "Your browser sends what you say to its speech service, and the connection failed. Check your connection, then try again.",
    ],
  ])("says what to do about %s", async (error, title, description) => {
    await dictateAndFail(error);
    expect(toast.error).toHaveBeenCalledWith(title, { description });
  });

  it("names HTTPS when the page may not ask for the microphone at all", async () => {
    await dictateAndFail("not-allowed", { secure: false });
    expect(toast.error).toHaveBeenCalledWith("This page can't use the microphone", {
      description:
        "Browsers open the microphone only on HTTPS or on localhost. Ask your deployment admin to serve the console over HTTPS.",
    });
  });

  it("says nothing was heard rather than that something broke", async () => {
    await dictateAndFail("no-speech");
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.info).toHaveBeenCalledWith("No speech heard", {
      description: "Check the microphone isn't muted, then try again.",
    });
  });

  it("stays quiet when the recognition was stopped", async () => {
    await dictateAndFail("aborted");
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it("keeps the general error for anything else", async () => {
    await dictateAndFail("language-not-supported");
    expect(toast.error).toHaveBeenCalledWith("Speech recognition error");
  });
});

describe("ChatInput while dictating", () => {
  it.each(["recording", "transcribing"] as const)(
    "while %s the box is read-only and nothing can be sent",
    async (phase) => {
      const onSend = vi.fn();
      const dictation = serverDictation();
      const { rerender, container } = render(
        <ChatInput
          onSend={onSend}
          dictation={dictation}
          isProcessing
          onStop={vi.fn()}
          controlsSlot={<span data-testid="agent-picker" />}
        />,
      );
      const box = screen.getByRole("textbox");
      await userEvent.type(box, "draft");

      const busy = moved(dictation, { phase });
      rerender(
        <ChatInput
          onSend={onSend}
          dictation={busy}
          isProcessing
          onStop={vi.fn()}
          controlsSlot={<span data-testid="agent-picker" />}
        />,
      );

      expect(box).toHaveAttribute("aria-readonly", "true");
      expect(box).toHaveAttribute("contenteditable", "false");
      fireEvent.keyDown(box, { key: "Enter" });
      fireEvent.submit(container.querySelector("form")!);
      expect(onSend).not.toHaveBeenCalled();
      expect(busy.actions.stop).toHaveBeenCalledTimes(phase === "recording" ? 1 : 0);
      // The row with the picker, stop-generating and Send stays on screen, inert:
      // the composer does not change under the page's dictation pill.
      expect(screen.getByTestId("agent-picker").closest("[inert]")).not.toBeNull();
      expect(
        screen.getByRole("button", { name: "Stop generating" }).closest("[inert]"),
      ).not.toHaveClass("hidden");

      fireEvent.keyDown(box, { key: "Escape" });
      expect(busy.actions.cancel).toHaveBeenCalledOnce();
      expect(messageOf(box)).toBe("draft");
    },
  );
  it("brings focus back to the box when dictation ends in a failure", () => {
    const dictation = serverDictation({}, { phase: "requesting" });
    const { rerender } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);
    const step = (state: Partial<DictationState>) =>
      rerender(<ChatInput onSend={vi.fn()} dictation={moved(dictation, state)} />);
    step({ phase: "recording" });
    step({ phase: "transcribing" });

    step({ phase: "failed", reason: "provider_error", canRetry: true });

    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("announces each step once, politely", () => {
    const dictation = serverDictation();
    const { rerender, container } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);
    const status = container.querySelector('[role="status"][aria-live="polite"]')!;
    const step = (state: Partial<DictationState>) =>
      rerender(<ChatInput onSend={vi.fn()} dictation={moved(dictation, state)} />);

    step({ phase: "recording" });
    expect(status).toHaveTextContent("Recording");
    step({ phase: "recording", remaining: 30 });
    expect(status).toHaveTextContent("30 seconds left");
    step({ phase: "recording", remaining: 29 });
    expect(status).toHaveTextContent("30 seconds left");
    step({ phase: "transcribing" });
    expect(status).toHaveTextContent("Transcribing");
    step({ phase: "failed" });
    expect(status).toHaveTextContent("Transcribing");
  });
});

describe("ChatInput inserting a transcript", () => {
  /** Type, put the caret or selection somewhere, press Dictate, and get the box back. */
  async function dictateInto(
    typed: string,
    selection: [number, number] | null,
    text: string,
  ): Promise<HTMLElement> {
    const dictation = serverDictation();
    const { rerender } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);
    const box = screen.getByRole("textbox");
    if (typed) await userEvent.type(box, typed);
    if (selection) select(box, ...selection);
    await pressDictate();

    rerender(
      <ChatInput onSend={vi.fn()} dictation={moved(dictation, { phase: "transcribing" })} />,
    );
    const done = moved(dictation, { phase: "idle", transcript: { id: 1, text } });
    rerender(<ChatInput onSend={vi.fn()} dictation={done} />);
    // The same transcript again is not a second insertion.
    rerender(<ChatInput onSend={vi.fn()} dictation={{ ...done }} />);
    return box;
  }

  it("lands at the caret saved when Dictate was pressed, and leaves the caret after it", async () => {
    const box = await dictateInto("Summarise the board pack and ", null, "focus on churn");

    expect(messageOf(box)).toBe("Summarise the board pack and focus on churn");
    await waitFor(() => expect(box).toHaveFocus());
    await waitFor(() => expect(caretOf(box)).toBe(messageOf(box).length));
  });

  it("replaces a selection", async () => {
    const box = await dictateInto("Summarise the board pack", [0, 9], "Shorten");

    expect(messageOf(box)).toBe("Shorten the board pack");
    await waitFor(() => expect(caretOf(box)).toBe(7));
  });

  it("adds a joining space after a word", async () => {
    const box = await dictateInto("Summarise", null, "the board pack");

    expect(messageOf(box)).toBe("Summarise the board pack");
  });

  it("adds a space after the transcript when a word follows the caret, and leaves the caret past it", async () => {
    const box = await dictateInto("Summarise pack", [10, 10], "the board");

    expect(messageOf(box)).toBe("Summarise the board pack");
    await waitFor(() => expect(caretOf(box)).toBe("Summarise the board ".length));
  });

  it("fills an empty box without a leading space", async () => {
    const box = await dictateInto("", null, "hello there");

    expect(messageOf(box)).toBe("hello there");
  });

  it("says how many words landed", async () => {
    await dictateInto("", null, "focus on   churn");

    expect(document.querySelector('[role="status"][aria-live="polite"]')).toHaveTextContent(
      "Inserted 3 words",
    );
  });

  it("counts words the way the strip does, which spaces alone would not", async () => {
    await dictateInto("", null, "我们明天开会");

    expect(document.querySelector('[role="status"][aria-live="polite"]')).toHaveTextContent(
      "Inserted 3 words",
    );
  });

  it("puts the note away on the next key, but not on a modifier alone", async () => {
    const dictation = serverDictation({}, { inserted: true, transcript: { id: 1, text: "hi" } });
    render(<ChatInput onSend={vi.fn()} dictation={dictation} />);
    const box = screen.getByRole("textbox");

    fireEvent.keyDown(box, { key: "Shift" });
    expect(dictation.actions.dismissInserted).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "a" });

    expect(dictation.actions.dismissInserted).toHaveBeenCalledOnce();
  });

  it("has nothing to put away when nothing was just inserted", () => {
    const dictation = serverDictation();
    render(<ChatInput onSend={vi.fn()} dictation={dictation} />);

    fireEvent.keyDown(screen.getByRole("textbox"), { key: "a" });

    expect(dictation.actions.dismissInserted).not.toHaveBeenCalled();
  });

  it("goes at the end, joined by a space, when the text was edited while a failure waited", async () => {
    const dictation = serverDictation();
    const { rerender } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);
    const box = screen.getByRole("textbox");
    const step = (state: Partial<DictationState>) =>
      rerender(<ChatInput onSend={vi.fn()} dictation={moved(dictation, state)} />);
    await pressDictate();
    step({ phase: "transcribing" });
    step({ phase: "failed", reason: "provider_error", canRetry: true });

    await userEvent.type(box, "Hello");
    // Retry, from the strip under the box: Dictate was not pressed again.
    step({ phase: "transcribing" });
    step({ phase: "idle", transcript: { id: 1, text: "focus on churn" } });

    expect(messageOf(box)).toBe("Hello focus on churn");
    await waitFor(() => expect(caretOf(box)).toBe(messageOf(box).length));
  });

  it("inserts nothing for a transcript nobody pressed Dictate for", () => {
    const dictation = serverDictation();
    const { rerender } = render(<ChatInput onSend={vi.fn()} dictation={dictation} />);

    rerender(
      <ChatInput
        onSend={vi.fn()}
        dictation={moved(dictation, { transcript: { id: 4, text: "stray" } })}
      />,
    );

    expect(messageOf(screen.getByRole("textbox"))).toBe("");
  });
});

describe("a run waiting for its person", () => {
  it("disables Stop while cancelling without showing Call", async () => {
    const stop = vi.fn();
    render(
      <ChatInput
        onSend={vi.fn()}
        canStop
        stopDisabled
        onStop={stop}
        idleSlot={<button>Call</button>}
      />,
    );
    const button = screen.getByRole("button", { name: "Stopping…" });
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(stop).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Call" })).not.toBeInTheDocument();
  });

  it("offers Stop instead of Call even though the parked turn is not streaming", async () => {
    const stop = vi.fn();
    render(
      <ChatInput
        onSend={vi.fn()}
        disabled
        isProcessing={false}
        canStop
        onStop={stop}
        idleSlot={<button>Call</button>}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    expect(stop).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Call" })).not.toBeInTheDocument();
  });
});

it("keeps the composer's layout when it is focused, and an unsent draft when focus leaves", async () => {
  const onSend = vi.fn();
  render(
    <>
      <button>Outside</button>
      <ChatInput onSend={onSend} />
    </>,
  );
  const editor = screen.getByRole("textbox");
  const form = editor.closest("form");
  await userEvent.type(editor, "Phone draft");
  // Focus marks nothing a stylesheet could rearrange the composer by.
  expect(form).not.toHaveAttribute("data-editing");
  await userEvent.click(screen.getByRole("button", { name: "Outside" }));
  expect(messageOf(editor)).toBe("Phone draft");
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(onSend).toHaveBeenCalledWith("Phone draft", undefined, undefined, undefined);
});

it.each([true, false])(
  "dismisses only the touch keyboard after each send (touch=%s)",
  async (touch) => {
    const media = window.matchMedia("");
    const match = vi.spyOn(window, "matchMedia").mockImplementation((query) => ({
      ...media,
      media: query,
      matches: touch && query === "(pointer: coarse)",
    }));
    try {
      const onSend = vi.fn();
      render(<ChatInput onSend={onSend} />);
      const editor = screen.getByRole("textbox");
      const form = editor.closest("form");
      if (!form) throw new Error("Missing composer form");
      await userEvent.click(editor);
      fireEvent.submit(form);
      expect(editor).toHaveFocus();
      expect(onSend).not.toHaveBeenCalled();
      for (const text of ["First", "Second"]) {
        await userEvent.type(editor, text);
        expect(editor).toHaveFocus();
        // The chat dock prevents mousedown from moving focus to Send.
        fireEvent.click(screen.getByRole("button", { name: "Send message" }));
        expect(onSend).toHaveBeenLastCalledWith(text, undefined, undefined, undefined);
        expect(document.activeElement === editor).toBe(!touch);
      }
      expect(onSend).toHaveBeenCalledTimes(2);
    } finally {
      match.mockRestore();
    }
  },
);

it("does not take touch-keyboard focus on arrival or when a reply finishes", async () => {
  const originalMatchMedia = window.matchMedia;
  const original = originalMatchMedia("");
  window.matchMedia = (query) => ({
    ...original,
    media: query,
    matches: query === "(pointer: coarse)",
  });
  try {
    const onSend = vi.fn();
    const view = (processing: boolean) => (
      <>
        <button>Read here</button>
        <ChatInput autoFocus onSend={onSend} isProcessing={processing} />
      </>
    );
    const { rerender } = render(view(false));
    const editor = screen.getByRole("textbox");
    expect(editor).not.toHaveFocus();
    const outside = screen.getByRole("button", { name: "Read here" });
    await userEvent.click(outside);
    rerender(view(true));
    rerender(view(false));
    expect(outside).toHaveFocus();
    await userEvent.click(editor);
    expect(editor).toHaveFocus();
  } finally {
    window.matchMedia = originalMatchMedia;
  }
});

describe("chat entry focus", () => {
  it("focuses the reused composer on each explicit new-chat request", async () => {
    const onSend = vi.fn();
    const view = (focusRequest: number, disabled = false) => (
      <>
        <button>New chat</button>
        <ChatInput autoFocus focusRequest={focusRequest} disabled={disabled} onSend={onSend} />
      </>
    );
    const { rerender } = render(view(0));
    const editor = screen.getByRole("textbox");
    await userEvent.click(screen.getByRole("button", { name: "New chat" }));
    expect(editor).not.toHaveFocus();
    rerender(view(1));
    expect(editor).toHaveFocus();
    expect(screen.getByRole("textbox")).toBe(editor);
    await userEvent.click(screen.getByRole("button", { name: "New chat" }));
    rerender(view(2, true));
    expect(editor).not.toHaveFocus();
    rerender(view(2));
    expect(editor).toHaveFocus();
  });

  it("takes focus from the navigation button that opened chat", () => {
    const opener = document.createElement("button");
    opener.textContent = "New chat";
    document.body.append(opener);
    opener.focus();
    try {
      const onSend = vi.fn();
      const { rerender } = render(<ChatInput autoFocus disabled onSend={onSend} />);
      expect(opener).toHaveFocus();
      rerender(<ChatInput autoFocus onSend={onSend} />);
      expect(screen.getByRole("textbox")).toHaveFocus();
    } finally {
      opener.remove();
    }
  });

  it("preserves a control deliberately used while the composer is connecting", async () => {
    const onSend = vi.fn();
    const view = (disabled: boolean) => (
      <>
        <button>Other control</button>
        <ChatInput autoFocus disabled={disabled} onSend={onSend} />
      </>
    );
    const { rerender } = render(view(true));
    await userEvent.click(screen.getByRole("button", { name: "Other control" }));
    rerender(view(false));
    expect(screen.getByRole("button", { name: "Other control" })).toHaveFocus();
  });

  it("focuses the writable composer on entry without another click", () => {
    render(<ChatInput autoFocus onSend={vi.fn()} />);
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("waits for readiness and does not steal focus again after reconnection", async () => {
    const onSend = vi.fn();
    const { rerender } = render(
      <>
        <button>Other control</button>
        <ChatInput autoFocus disabled onSend={onSend} />
      </>,
    );
    expect(screen.getByRole("textbox")).not.toHaveFocus();
    rerender(
      <>
        <button>Other control</button>
        <ChatInput autoFocus onSend={onSend} />
      </>,
    );
    expect(screen.getByRole("textbox")).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Other control" }));
    rerender(
      <>
        <button>Other control</button>
        <ChatInput autoFocus disabled onSend={onSend} />
      </>,
    );
    rerender(
      <>
        <button>Other control</button>
        <ChatInput autoFocus onSend={onSend} />
      </>,
    );
    expect(screen.getByRole("button", { name: "Other control" })).toHaveFocus();
  });

  it("leaves an actively used control alone while the connection becomes ready", async () => {
    const onSend = vi.fn();
    const { rerender } = render(
      <>
        <input aria-label="Another field" />
        <ChatInput autoFocus disabled onSend={onSend} />
      </>,
    );
    await userEvent.click(screen.getByRole("textbox", { name: "Another field" }));
    rerender(
      <>
        <input aria-label="Another field" />
        <ChatInput autoFocus onSend={onSend} />
      </>,
    );
    expect(screen.getByRole("textbox", { name: "Another field" })).toHaveFocus();
  });
});

it("distinguishes an empty focus from writing", async () => {
  render(<ChatInput onSend={vi.fn()} />);
  const editor = screen.getByRole("textbox");
  const form = editor.closest("form");
  await userEvent.click(editor);
  expect(form).not.toHaveAttribute("data-drafting");
  await userEvent.type(editor, "Draft");
  expect(form).toHaveAttribute("data-drafting", "true");
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(form).not.toHaveAttribute("data-drafting");
});

describe("clean composer draft actions", () => {
  it("keeps dictation next to Call or Send in the main chat", async () => {
    const send = vi.fn();
    render(
      <MainChatContext.Provider value={true}>
        <ChatInput onSend={send} idleSlot={<button type="button">Call</button>} />
      </MainChatContext.Provider>,
    );
    const mic = screen.getByRole("button", { name: "Voice input" });
    expect(mic).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
    expect(screen.getByRole("button", { name: "Call" })).toBeEnabled();
    await userEvent.type(screen.getByRole("textbox"), "Hello");
    expect(screen.getByRole("button", { name: "Send message" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Voice input" })).toBe(mic);
    expect(screen.queryByRole("button", { name: "Call" })).toBeNull();
    await userEvent.clear(screen.getByRole("textbox"));
    expect(screen.getByRole("button", { name: "Voice input" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
    expect(screen.getByRole("button", { name: "Call" })).toBeEnabled();
    expect(send).not.toHaveBeenCalled();
  });

  it("preserves Stop when the turn is waiting rather than streaming", async () => {
    const stop = vi.fn();
    render(
      <MainChatContext.Provider value={true}>
        <ChatInput onSend={vi.fn()} canStop onStop={stop} />
      </MainChatContext.Provider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    expect(stop).toHaveBeenCalledOnce();
  });
});

it("releases pending image previews when upload fails or the composer unmounts", async () => {
  let rejectUpload: (reason: Error) => void = () => {};
  state.upload.mockImplementation(
    () =>
      new Promise((_, reject) => {
        rejectUpload = reject;
      }),
  );
  const view = render(<ChatInput onSend={vi.fn()} />);
  const file = new File(["png"], "photo.png", { type: "image/png" });
  await userEvent.upload(
    view.container.querySelector<HTMLInputElement>('input[type="file"]')!,
    file,
  );
  expect(screen.getByRole("img", { name: file.name })).toHaveAttribute("src", "blob:pending-image");
  rejectUpload(new Error("Unavailable"));
  await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledOnce());
  expect(toast.error).toHaveBeenCalled();
  await userEvent.upload(
    view.container.querySelector<HTMLInputElement>('input[type="file"]')!,
    file,
  );
  view.unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
  rejectUpload(new Error("Unmounted"));
  await act(async () => {});
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
});

it("does not move focus from a reader's control when a reply finishes", () => {
  const onSend = vi.fn();
  const view = render(
    <>
      <button>Inspect source</button>
      <ChatInput onSend={onSend} isProcessing />
    </>,
  );
  const control = screen.getByRole("button", { name: "Inspect source" });
  control.focus();
  view.rerender(
    <>
      <button>Inspect source</button>
      <ChatInput onSend={onSend} isProcessing={false} />
    </>,
  );
  expect(control).toHaveFocus();
});

describe("the empty box", () => {
  it("names who answers, the same on every screen", () => {
    render(<ChatInput onSend={vi.fn()} agentName="AgenticOS" />);
    expect(screen.getByRole("textbox", { name: "Message AgenticOS" })).toBeInTheDocument();
  });

  it("says who in general before the agent is known", () => {
    render(<ChatInput onSend={vi.fn()} />);
    expect(screen.getByRole("textbox", { name: "Message your agent" })).toBeInTheDocument();
  });
});

describe("draft recovery", () => {
  it("preserves an attached file while waiting for the picker and restores only text after send", async () => {
    const file = uploaded({ filename: "notes.txt", size: 2 });
    state.upload.mockResolvedValue(file);
    const onSend = vi.fn();
    const { container, rerender } = render(<ChatInput onSend={onSend} missingRecipient />);
    pick(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["hi"], "notes.txt", { type: "text/plain" }),
    );
    await screen.findByText("notes.txt");
    const editor = screen.getByRole("textbox");
    await userEvent.type(editor, "first{Enter}");
    expect(screen.getByText("notes.txt")).toBeVisible();
    expect(onSend).not.toHaveBeenCalled();
    rerender(<ChatInput onSend={onSend} agentId="a-1" />);
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("first", [file.id], [file], undefined);
    fireEvent.keyDown(editor, { key: "z", ctrlKey: true });
    expect(messageOf(editor)).toBe("first");
    expect(screen.queryByText("notes.txt")).toBeNull();
  });

  it("keeps a list editable until a recipient is available", async () => {
    const onSend = vi.fn();
    const { rerender } = render(<ChatInput onSend={onSend} missingRecipient />);
    const editor = screen.getByRole("textbox");
    await userEvent.type(editor, "- one{Shift>}{Enter}{/Shift}two{Enter}");
    expect(messageOf(editor)).toBe("- one\n- two");
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
    expect(onSend).not.toHaveBeenCalled();
    rerender(<ChatInput onSend={onSend} agentId="a-1" />);
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(onSend.mock.calls[0]?.[0]).toBe("- one\n- two");
    expect(messageOf(editor)).toBe("");
  });

  it.each([{ metaKey: true }, { ctrlKey: true }])(
    "starts a new line on Enter and sends with %j once Enter is set not to send",
    async (modifier) => {
      useChatReadingStore.getState().set({ enterSends: false });
      const onSend = vi.fn();
      render(<ChatInput onSend={onSend} />);
      const editor = screen.getByRole("textbox");
      await userEvent.type(editor, "one{Enter}two");
      expect(onSend).not.toHaveBeenCalled();
      expect(messageOf(editor)).toBe("one\ntwo");
      fireEvent.keyDown(editor, { key: "Enter", ...modifier });
      expect(onSend.mock.calls[0]?.[0]).toBe("one\ntwo");
      useChatReadingStore.getState().set({ enterSends: true });
    },
  );

  it.each([{ metaKey: true }, { ctrlKey: true }])(
    "restores cleared text once in the same conversation with %j",
    async (modifier) => {
      const onSend = vi.fn();
      const { rerender } = render(<ChatInput onSend={onSend} undoScope="c-1" />);
      const editor = screen.getByRole("textbox");
      await userEvent.type(editor, "first{Enter}");
      fireEvent.keyDown(editor, { key: "z", ...modifier });
      expect(messageOf(editor)).toBe("first");
      expect(onSend).toHaveBeenCalledOnce();
      fireEvent.keyDown(editor, { key: "Enter" });
      rerender(<ChatInput onSend={onSend} undoScope="c-2" />);
      fireEvent.keyDown(editor, { key: "z", ...modifier });
      expect(messageOf(editor)).toBe("");
    },
  );
});

it("says where the composer stood whether sent by Enter or by the button", async () => {
  const launch = vi.spyOn(flight, "launchMessage");
  const { container } = render(
    <div className="composer-box">
      <ChatInput onSend={vi.fn()} />
    </div>,
  );
  const composer = container.firstElementChild;
  const box = screen.getByRole("textbox");
  await userEvent.type(box, "No mention here{Enter}");
  expect(launch).toHaveBeenLastCalledWith("No mention here", composer);
  await userEvent.type(box, "Nor here");
  await userEvent.click(screen.getByRole("button", { name: /^Send/ }));
  expect(launch).toHaveBeenLastCalledWith("Nor here", composer);
});
