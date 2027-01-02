import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { type PropsWithChildren } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { messageOf } from "@/components/chat/composer-editor";
import { levelOptions, shareInput } from "@/components/sharing/grants";
import { useAppWorkspace, type Draft } from "@/hooks/use-app-workspace";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { permissionsOf } from "@/test-utils/role-catalog";
import { useAuthStore } from "@/stores";
import { useOnboardingStore } from "@/stores/onboarding-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { CreateApp } from "./create-app";
import { AppHistory, changedText } from "./app-history";
import { AppReview } from "./app-review";
import { parseSuggestions } from "./comment-thread";
import { compileValues, readLinks } from "./app-values";
import { AppWorkspace } from "./app-workspace";
import { createDeck, parseDeck } from "./slide-format";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/sharing/sharing-panel", () => ({ SharingPanel: () => null }));
const useCommentMembers = vi.hoisted(() =>
  vi.fn(() => ({ members: [{ user_id: "person", full_name: "Mary" }] })),
);
vi.mock("@/hooks/use-members", () => ({ useMembers: useCommentMembers }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({
    agents: [
      {
        id: "editor",
        name: "Proofreader",
        slug: "proofreader",
        avatar_color: 4,
        status: "published",
        can_run: true,
      },
      { id: "draft", name: "Unpublished", status: "draft", can_run: true },
      { id: "restricted", name: "Restricted", status: "published", can_run: false },
      { id: "team", name: "Team", status: "published", can_run: true, kind: "team" },
    ],
  }),
}));
vi.mock("./document-editor", () => ({ DocumentEditor: () => null }));
vi.mock("./slide-editor", () => ({ SlideEditor: () => null }));
vi.mock("./html-editor", () => ({ HtmlEditor: () => null }));

function writeComment(input: HTMLElement, value: string) {
  input.textContent = value;
  const range = document.createRange();
  range.selectNodeContents(input);
  range.collapse(false);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent.input(input);
}

const draft: Draft = {
  revision: 1,
  base_version_id: null,
  content: "Red blue",
  published: false,
  outdated: false,
  media_type: "text/markdown",
};
const poll = { draft, editors: [] };
const id = "ce34e203-3849-455e-96b6-6b305278a565";
const token = "{{table:" + id + ":" + id + ":" + id + "}}";

function wrapper() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  // The shared mention palette checks directory access before showing a person's presence.
  client.setQueryDefaults(qk.organizations.permissions("current"), {
    initialData: permissionsOf("member"),
    staleTime: Infinity,
  });
  return function Provider({ children }: PropsWithChildren) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("Linked values", () => {
  it("takes one snapshot per field, including every occurrence, without introducing Markdown", () => {
    const value = "**live**";
    const refs = new Map([[token, value]]);
    expect(readLinks("a " + token + " b " + token)).toHaveLength(1);
    expect(readLinks("{{table:../path:value:cell}}")).toHaveLength(0);
    expect(compileValues("x " + token + " / " + token, false, refs)).toBe(
      "x &#42;&#42;live&#42;&#42; / &#42;&#42;live&#42;&#42;",
    );
    expect(compileValues("[unsafe](" + token + ")", false, refs)).toBeNull();
    expect(compileValues("~~~agenticos-visual\n" + token + "\n~~~", false, refs)).toBeNull();
    expect(compileValues("plain", false, new Map())).toBe("plain");
    expect(compileValues(token, false, new Map([["another", "other"]]))).toBeNull();
  });
  it("keeps a linked slide editable and escapes script delimiters", () => {
    const slide = createDeck(token);
    const result = compileValues(slide, true, new Map([[token, "</script>yes"]]));
    expect(result).not.toContain("</script>yes");
    expect(parseDeck(result ?? "")?.slides[0]?.items).toContainEqual(
      expect.objectContaining({ text: "</script>yes" }),
    );
    expect(compileValues(slide, true, new Map([[token, "a".repeat(9000)]]))).toBeNull();
  });
});

describe("Review", () => {
  const props = {
    id,
    version: "v1",
    quote: "blue",
    clearQuote: vi.fn(),
    close: vi.fn(),
    threadId: null,
  };
  const note = {
    id: "a",
    author: "Mark",
    created_at: "2026-04-04T11:08:00Z",
    body: "Suggest green",
    quote: "blue",
    replacement: "green",
    resolved: false,
    parent_id: null,
    agent_id: null,
    decision: null,
  };
  const writer = {
    id: "writer",
    email: "writer@example.test",
    is_active: true,
    created_at: "2026-04-04T11:00:00Z",
  };
  const requestDiscussion = {
    access: "comment",
    comments: [
      {
        ...note,
        author_id: writer.id,
        agent_id: "editor",
        request_id: "request",
        replacement: null,
      },
    ],
  };

  it("only offers comment access for Apps and sends it separately from the grant level", () => {
    expect(levelOptions("artifact").map((o) => o.value)).toEqual(["read", "comment", "edit"]);
    expect(levelOptions("agent").some((o) => o.value === "comment")).toBe(false);
    expect(shareInput({ kind: "user", id }, "comment")).toEqual({
      subject_user_id: id,
      level: "read",
      discussion: "comment",
    });
    expect(shareInput({ kind: "group", id }, "read")).toEqual({
      subject_group_id: id,
      level: "read",
    });
    expect(shareInput({ kind: "user", id }, "edit")).not.toHaveProperty("discussion");
  });
  it("retries a failed request and keeps invalid agent output out of the discussion", async () => {
    const original = useAuthStore.getState().user;
    useAuthStore.setState({ user: writer });
    const get = vi
      .spyOn(apiClient, "get")
      .mockResolvedValueOnce(requestDiscussion)
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValueOnce({
        status: "completed",
        result: { status: "completed", output: "No changes" },
      });
    const { unmount } = render(<AppReview {...props} />, { wrapper: wrapper() });
    try {
      fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
      await screen.findByText("Couldn’t load the result.");
      expect(get).toHaveBeenCalledTimes(3);
      expect(screen.queryByText("Share suggestion")).toBeNull();
    } finally {
      unmount();
      useAuthStore.setState({ user: original });
    }
  });

  it("retries the resumed run after a transcript outage without submitting a second request", async () => {
    const original = useAuthStore.getState().user;
    useAuthStore.setState({ user: writer });
    const output = JSON.stringify([{ before: "blue", after: "navy" }]);
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    const get = vi
      .spyOn(apiClient, "get")
      .mockResolvedValueOnce(requestDiscussion)
      .mockResolvedValueOnce({
        status: "completed",
        conversation_id: "chat",
        result: { status: "awaiting_answer", run_id: "run" },
      })
      .mockResolvedValueOnce({ status: "completed" })
      .mockRejectedValueOnce(new Error("transcript unavailable"))
      .mockResolvedValueOnce({ status: "completed" })
      .mockResolvedValueOnce({ items: [{ role: "assistant", run_id: "run", content: output }] });
    const { unmount } = render(<AppReview {...props} />, { wrapper: wrapper() });
    try {
      fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
      expect(await screen.findByText("navy")).toBeVisible();
      expect(get.mock.calls.map(([path]) => path).slice(2)).toEqual([
        "/runs/run",
        "/runs/run/transcript",
        "/runs/run",
        "/runs/run/transcript",
      ]);
      expect(post).not.toHaveBeenCalled();
    } finally {
      unmount();
      useAuthStore.setState({ user: original });
    }
  });

  it("stops a resumed review before reading a transcript after a session change", async () => {
    const { user, sessionGeneration } = useAuthStore.getState();
    useAuthStore.setState({ user: writer });
    const pending = Promise.withResolvers<{ status: string }>();
    const get = vi
      .spyOn(apiClient, "get")
      .mockResolvedValueOnce(requestDiscussion)
      .mockResolvedValueOnce({
        status: "completed",
        conversation_id: "chat",
        result: { status: "awaiting_answer", run_id: "run" },
      })
      .mockImplementationOnce(() => pending.promise);
    const { unmount } = render(<AppReview {...props} />, { wrapper: wrapper() });
    try {
      await waitFor(() => expect(get).toHaveBeenCalledWith("/runs/run", expect.anything()));
      unmount();
      useAuthStore.setState({ sessionGeneration: sessionGeneration + 1 });
      await act(async () => {
        pending.resolve({ status: "completed" });
        await pending.promise;
      });
      expect(get).toHaveBeenCalledTimes(3);
    } finally {
      unmount();
      useAuthStore.setState({ user, sessionGeneration });
    }
  });

  it("ignores an empty submission, deduplicates mentions and refuses completion in another account", async () => {
    const { sessionGeneration } = useAuthStore.getState();
    const pending = Promise.withResolvers<unknown>();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockImplementationOnce(() => pending.promise);
    const clearQuote = vi.fn();
    const { unmount } = render(<AppReview {...props} clearQuote={clearQuote} />, {
      wrapper: wrapper(),
    });
    try {
      const input = await screen.findByRole("textbox", { name: "Add a comment" });
      const form = input.closest("form");
      if (!form) throw new Error("Missing form");
      fireEvent.submit(form);
      expect(post).not.toHaveBeenCalled();
      for (const value of ["@", "@Mary and @"]) {
        writeComment(input, value);
        fireEvent.mouseDown(await screen.findByRole("option", { name: "Mary" }));
      }
      fireEvent.submit(form);
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({ mentions: ["person"] }),
          expect.anything(),
        ),
      );
      unmount();
      useAuthStore.setState({ sessionGeneration: sessionGeneration + 1 });
      await act(async () => {
        pending.resolve({});
        await pending.promise;
      });
      expect(clearQuote).not.toHaveBeenCalled();
    } finally {
      unmount();
      useAuthStore.setState({ sessionGeneration });
    }
  });
  it("propagates unexpected decoding failures instead of reporting invalid suggestions", () => {
    const failure = new RangeError("decoder exhausted");
    vi.spyOn(JSON, "parse").mockImplementationOnce(() => {
      throw failure;
    });
    expect(() => parseSuggestions("[]", "word")).toThrow(failure);
  });
  it("reports unexpected renderer failures outside schema validation", () => {
    const values = new Map([[token, "value"]]);
    const problem = new Error("failed resolving value");
    vi.spyOn(values, "get").mockImplementationOnce(() => {
      throw problem;
    });
    expect(() => compileValues(token, false, values)).toThrow(problem);
  });
  it("rejects ambiguous and overlapping agent proposals", () => {
    expect(parseSuggestions("not-json", "word")).toEqual([]);
    expect(parseSuggestions("null", "word")).toEqual([]);
    const first = { before: "Red", after: "Green" };
    const second = { before: "blue", after: "purple" };
    const candidates = [
      first,
      { before: "ed", after: "X" },
      { before: "!", after: "?" },
      { before: "missing", after: "value" },
      second,
    ];
    expect(
      parseSuggestions(
        "\x60\x60\x60json\n" + JSON.stringify(candidates) + "\n\x60\x60\x60",
        "Red blue!!",
      ),
    ).toEqual([first, second]);
    expect(changedText("Red blue", "Red violet")).toEqual(["blue", "violet"]);
  });
  it("shows a linked reply’s thread first on a phone without changing the saved order", async () => {
    const notes = [
      note,
      { ...note, id: "b", body: "Second" },
      { ...note, id: "c", parent_id: "b", body: "Reply here" },
    ];
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    try {
      vi.spyOn(apiClient, "get").mockResolvedValue({ access: "view", comments: notes });
      const { container } = render(<AppReview {...props} threadId="c" />, { wrapper: wrapper() });
      expect(await screen.findByText("Reply here")).toBeInTheDocument();
      expect(container.querySelector("[data-linked=true]")).toHaveTextContent("Second");
      expect(notes[0]?.id).toBe("a");
    } finally {
      vi.mocked(usePhoneLayout).mockReturnValue(false);
    }
  });

  it("focuses a new selection and dates both the thread and each reply", async () => {
    const reply = {
      ...note,
      id: "b",
      parent_id: note.id,
      created_at: "2026-04-04T12:13:00Z",
      body: "Agreed",
      replacement: null,
    };
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [note, reply] });
    const { container } = render(<AppReview {...props} compose={1} />, { wrapper: wrapper() });
    expect(await screen.findByRole("textbox", { name: "Add a comment" })).toHaveFocus();
    const times = Array.from(container.querySelectorAll("time"));
    expect(times.map((time) => time.dateTime)).toEqual([note.created_at, reply.created_at]);
    expect(times[0]?.title).toMatch(/2026.*:08/);
    expect(times[1]?.title).toMatch(/2026.*:13/);
  });
  it("draws an agent's comment in the colour chosen for the agent", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({
      access: "view",
      comments: [{ ...note, agent_id: "editor" }],
    });
    const { container } = render(<AppReview {...props} />, { wrapper: wrapper() });
    await screen.findByText("Suggest green");

    expect(container.querySelector('[data-agent-avatar="editor"] g.mo-root path')).toHaveStyle({
      fill: "var(--avatar-4)",
    });
  });
  it("keeps read-only discussions read-only", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "view", comments: [note] });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    expect(await screen.findByText("Suggest green")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use it" })).not.toBeInTheDocument();
  });
  it("reopens the original thread without repeating a past decision or exposing former members", async () => {
    const user = userEvent.setup();
    const patch = vi.spyOn(apiClient, "patch").mockResolvedValue(null);
    vi.spyOn(apiClient, "get").mockResolvedValue({
      access: "edit",
      comments: [
        { ...note, resolved: true, author: "", decision: "accepted" },
        { ...note, id: "b", parent_id: note.id, author: "", body: "Done", replacement: null },
      ],
    });
    render(<AppReview {...props} draft={draft} refresh={vi.fn()} />, { wrapper: wrapper() });
    expect(await screen.findByText("Accepted")).toBeVisible();
    expect(screen.getAllByText("Former member")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Use it" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Reply" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Reopen" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith(
        "/apps/" + id + "/comments/" + note.id,
        { resolved: false },
        expect.anything(),
      ),
    );
  });

  it("takes an editor to the draft to review a published suggestion", async () => {
    const edit = vi.fn();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "edit", comments: [note] });
    render(<AppReview {...props} edit={edit} />, { wrapper: wrapper() });
    fireEvent.click(await screen.findByRole("button", { name: "Edit draft" }));
    expect(edit).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Use it" })).toBeNull();
  });

  it("keeps typed comments across an outage and removes them on access loss", async () => {
    vi.useFakeTimers();
    const response = { access: "comment", comments: [] };
    vi.spyOn(apiClient, "get")
      .mockResolvedValueOnce(response)
      .mockRejectedValueOnce(new ApiError(502, "Unavailable"))
      .mockResolvedValueOnce(response)
      .mockRejectedValueOnce(new ApiError(403, "Revoked"));
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const tick = async (ms: number) => {
      await act(() => vi.advanceTimersByTimeAsync(ms));
      await act(() => vi.advanceTimersByTimeAsync(5));
    };
    await tick(5);
    const input = screen.getByRole("textbox", { name: "Add a comment" });
    writeComment(input, "A draft");
    await tick(5000);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Post" })).toBeDisabled();
    expect(messageOf(screen.getByRole("textbox"))).toBe("A draft");
    await tick(5000);
    expect(messageOf(screen.getByRole("textbox"))).toBe("A draft");
    expect(screen.getByRole("button", { name: "Post" })).toBeEnabled();
    await tick(5000);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("follows a parked suggestion through approval to the final turn in its own run", async () => {
    const original = useAuthStore.getState().user;
    useAuthStore.setState({ user: writer });
    vi.useFakeTimers();
    const completed = JSON.stringify([{ before: "blue", after: "navy" }]);
    let paused = true;
    vi.spyOn(apiClient, "get").mockImplementation(async (path) => {
      if (path.includes("/comments")) return requestDiscussion;
      if (path === "/run-requests/request")
        return {
          status: "completed",
          conversation_id: "chat-id",
          result: { status: "awaiting_approval", run_id: "run-id", output: "" },
        };
      if (path === "/runs/run-id") return { status: paused ? "awaiting_approval" : "completed" };
      if (path === "/runs/run-id/transcript")
        return {
          items: [
            { role: "assistant", run_id: "run-id", content: completed },
            { role: "assistant", run_id: "another", content: "ignore" },
          ],
        };
      throw new Error(path);
    });
    try {
      render(<AppReview {...props} />, { wrapper: wrapper() });
      await act(() => vi.advanceTimersByTimeAsync(20));
      await act(() => vi.advanceTimersByTimeAsync(20));
      expect(screen.getByRole("link", { name: "Waiting for approval" })).toHaveAttribute(
        "href",
        "/chat?id=chat-id",
      );
      paused = false;
      await act(() => vi.advanceTimersByTimeAsync(2600));
      expect(screen.getByText("navy")).toBeVisible();
      const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
      fireEvent.click(screen.getByRole("button", { name: "Share suggestion" }));
      await act(() => vi.advanceTimersByTimeAsync(5));
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments",
        expect.objectContaining({ quote: "blue", replacement: "navy", version_id: "v1" }),
        expect.anything(),
      );
    } finally {
      act(() => useAuthStore.setState({ user: original }));
    }
  });

  it("shares and accepts an agent's proposal in one press, for an editor with a draft", async () => {
    const original = useAuthStore.getState().user;
    useAuthStore.setState({ user: writer });
    vi.spyOn(apiClient, "get").mockImplementation(async (path) =>
      path.includes("/comments")
        ? { ...requestDiscussion, access: "edit" }
        : {
            status: "completed",
            result: {
              status: "completed",
              output: JSON.stringify([{ before: "blue", after: "navy" }]),
            },
          },
    );
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "shared" });
    const refresh = vi.fn();
    const { unmount } = render(
      <AppReview {...props} version={null} draft={draft} refresh={refresh} />,
      { wrapper: wrapper() },
    );
    try {
      fireEvent.click(await screen.findByRole("button", { name: "Use it" }));
      await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
      expect(post.mock.calls.map(([path, body]) => [path, body])).toEqual([
        [
          "/apps/" + id + "/comments",
          expect.objectContaining({ quote: "blue", replacement: "navy", version_id: null }),
        ],
        [
          "/apps/" + id + "/comments/shared/decision",
          { accept: true, revision: 1, base_version_id: null },
        ],
      ]);
    } finally {
      unmount();
      useAuthStore.setState({ user: original });
    }
  });

  it("rejects a suggestion without touching the draft", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "edit", comments: [note] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue(draft);
    render(<AppReview {...props} draft={draft} refresh={vi.fn()} />, { wrapper: wrapper() });
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments/a/decision",
        { accept: false, revision: 1, base_version_id: null },
        expect.anything(),
      ),
    );
  });

  it("holds an anchored comment until its revision saves", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "edit", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    const pending = Promise.withResolvers<Draft>();
    const savedRevision = vi.fn(() => pending.promise);
    render(<AppReview {...props} version={null} draft={draft} savedRevision={savedRevision} />, {
      wrapper: wrapper(),
    });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    writeComment(input, "Review this");
    fireEvent.click(screen.getByRole("button", { name: "Post" }));
    await waitFor(() => expect(savedRevision).toHaveBeenCalledOnce());
    expect(post).not.toHaveBeenCalled();
    pending.resolve(draft);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments",
        expect.objectContaining({ quote: "blue", body: "Review this" }),
        expect.anything(),
      ),
    );
  });
  it("refuses a decision when the draft changed", async () => {
    const failed = vi.spyOn(toast, "error");
    vi.spyOn(apiClient, "get").mockResolvedValue({
      access: "edit",
      comments: [{ ...note, author_id: "mark" }],
    });
    const post = vi.spyOn(apiClient, "post");
    const savedRevision = vi.fn().mockResolvedValue(null);
    render(
      <AppReview
        {...props}
        version={null}
        draft={draft}
        refresh={vi.fn()}
        savedRevision={savedRevision}
      />,
      { wrapper: wrapper() },
    );
    fireEvent.click(await screen.findByRole("button", { name: "Use it" }));
    await waitFor(() => expect(failed).toHaveBeenCalled());
    expect(savedRevision).toHaveBeenCalledOnce();
    expect(post).not.toHaveBeenCalled();
  });

  it("recovers after a failed resolution and keeps replies on the correct discussion", async () => {
    const toggle = vi.fn(),
      clearQuote = vi.fn();
    const user = userEvent.setup();
    const failed = vi.spyOn(toast, "error");
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "edit", comments: [note] });
    const patch = vi
      .spyOn(apiClient, "patch")
      .mockRejectedValueOnce(new ApiError(403, "revoked"))
      .mockResolvedValue(null);
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    render(<AppReview {...props} clearQuote={clearQuote} draft={draft} toggle={toggle} />, {
      wrapper: wrapper(),
    });
    expect(await screen.findByText(note.body)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Published version" }));
    expect(toggle).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Editors only" }));
    expect(toggle).toHaveBeenCalledOnce();
    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(clearQuote).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Resolve" }));
    await waitFor(() => expect(failed).toHaveBeenCalledOnce());
    expect(patch).toHaveBeenCalledWith(
      "/apps/" + id + "/comments/a",
      { resolved: true },
      expect.anything(),
    );
    const input = screen.getByRole("textbox", { name: "Reply" });
    await user.type(input, "  {Enter}");
    expect(post).not.toHaveBeenCalled();
    await user.clear(input);
    await user.type(input, "Done{Enter}");
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments",
        expect.objectContaining({
          version_id: "v1",
          body: "Done",
          parent_id: "a",
          mentions: [],
          quote: "",
        }),
        expect.anything(),
      ),
    );
  });

  it("distinguishes a missing revision list from an error and trims the common suffix", async () => {
    expect(changedText("Red blue", "Red dark blue")).toEqual(["", "dark "]);
    vi.spyOn(apiClient, "get")
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new ApiError(503, "offline"));
    const { rerender } = render(<AppHistory id={id} revision={1} />, { wrapper: wrapper() });
    expect(await screen.findByText("No edits yet")).toBeVisible();
    rerender(<AppHistory id={id} revision={2} />);
    expect(await screen.findByRole("alert")).toBeVisible();
  });
  it("compares adjacent saved revisions and collapses the selected change", async () => {
    const row = { author: "Alex", created_at: "2026-01-02T03:04:05Z", published: false };
    vi.spyOn(apiClient, "get").mockImplementation(async (path) => {
      if (path.endsWith("/revisions"))
        return [
          { ...row, revision: 2 },
          { ...row, author: "", published: true, revision: 1 },
        ];
      if (path.endsWith("/2")) return { content: "Red violet" };
      return { content: "Red blue" };
    });
    render(<AppHistory id={id} revision={2} />, { wrapper: wrapper() });
    const second = await screen.findByText("#2");
    fireEvent.click(second);
    expect(await screen.findByText("violet")).toBeVisible();
    expect(screen.getByText("blue")).toBeVisible();
    fireEvent.click(second);
    expect(screen.queryByText("violet")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("#1"));
    expect(await screen.findByText("Red blue")).toBeVisible();
  });

  it("lists only runnable published agents and dismisses suggestions on blur without losing text", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    await user.type(input, "Ask @");
    const menu = within(screen.getByRole("listbox", { name: "Mention someone" }));
    expect(menu.getByRole("option", { name: "Proofreader" })).toBeVisible();
    expect(menu.queryByRole("option", { name: /Unpublished|Restricted|Team/ })).toBeNull();
    await user.click(document.body);
    expect(input).not.toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(messageOf(input)).toBe("Ask @");
  });

  it("keeps the end of a comment after an over-limit insertion and blocks submission", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    const original = "x".repeat(7997) + "YZ";
    writeComment(input, original);
    writeComment(input, "abc" + original);
    expect(messageOf(input)).toBe("abc" + original);
    expect(screen.getByText("8002 / 8000")).toBeVisible();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(post).not.toHaveBeenCalled();
    writeComment(input, "a" + original);
    expect(screen.getByRole("button", { name: "Post" })).toBeEnabled();
  });

  it("keeps distinct recipients with the same display name after editing", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    await useCommentMembers.withImplementation(
      () => ({ members: ["one", "two"].map((user_id) => ({ user_id, full_name: "Alex" })) }),
      async () => {
        render(<AppReview {...props} />, { wrapper: wrapper() });
        const input = await screen.findByRole("textbox", { name: "Add a comment" });
        writeComment(input, "@");
        fireEvent.mouseDown(screen.getAllByRole("option", { name: "Alex" })[0]!);
        writeComment(input, messageOf(input) + "@");
        fireEvent.mouseDown(screen.getAllByRole("option", { name: "Alex" })[1]!);
        writeComment(input, messageOf(input) + "thanks");
        fireEvent.click(screen.getByRole("button", { name: "Post" }));
        await waitFor(() =>
          expect(post).toHaveBeenCalledWith(
            expect.anything(),
            expect.objectContaining({ mentions: ["one", "two"] }),
            expect.anything(),
          ),
        );
      },
    );
  });

  it("leaves the draft intact when a mention no longer fits or editing is disabled", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const { rerender } = render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    const full = "a".repeat(7998) + " @";
    writeComment(input, full);
    fireEvent.mouseDown(screen.getByRole("option", { name: "Mary" }));
    expect(messageOf(input)).toBe(full);
    writeComment(input, "Ask @");
    const handled = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
    handled.preventDefault();
    fireEvent(input, handled);
    expect(messageOf(input)).toBe("Ask @");
    rerender(<AppReview {...props} disabled />);
    fireEvent.mouseDown(screen.getByRole("option", { name: "Mary" }));
    expect(messageOf(input)).toBe("Ask @");
    expect(input.querySelector('[data-chip="mention"]')).toBeNull();
  });

  it("uses the chat palette to select an agent without posting on the first Enter", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    await user.type(input, "Review @");
    const menu = screen.getByRole("listbox", { name: "Mention someone" });
    expect(menu).toHaveTextContent("People");
    expect(menu).toHaveTextContent("Agents");
    await user.keyboard("{ArrowDown}");
    const option = within(menu).getByRole("option", { name: "Proofreader", selected: true });
    expect(input).toHaveAttribute("aria-activedescendant", option.id);
    await user.keyboard("{Enter}");
    expect(post).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input.querySelector('[data-chip="mention"]')).toHaveTextContent("Proofreader");
    expect(messageOf(input)).toBe("Review @Proofreader ");
    expect(screen.getByRole("button", { name: "Ask an agent" })).toBeEnabled();
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments",
        expect.objectContaining({
          agent_id: "editor",
          mentions: [],
          body: "Review @Proofreader",
          quote: "blue",
        }),
        expect.anything(),
      ),
    );
  });

  it("dismisses suggestions and keeps typed text without offering agents for a general comment", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    render(<AppReview {...props} quote="" />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    await user.type(input, "Hello ");
    await user.click(screen.getByRole("button", { name: "Mention someone" }));
    expect(messageOf(input)).toBe("Hello @");
    await user.keyboard("{Escape}");
    await user.clear(input);
    await user.type(input, "Contact user@example.org");
    expect(screen.queryByRole("listbox")).toBeNull();
    await user.keyboard(" @");
    expect(screen.queryByRole("option", { name: "Proofreader" })).toBeNull();
    await user.keyboard("Ma{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(messageOf(input)).toBe("Contact user@example.org @Ma");
    await user.keyboard("r{Tab}");
    expect(messageOf(input)).toBe("Contact user@example.org @Mary ");
    expect(input).toHaveFocus();
  });

  it("posts on Enter, keeps Shift+Enter line breaks and ignores composition and repeats", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    await user.type(input, "{Enter}First{Shift>}{Enter}{/Shift}Second");
    expect(messageOf(input)).toBe("First\nSecond");
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
    fireEvent.keyDown(input, { key: "Enter", repeat: true });
    expect(post).not.toHaveBeenCalled();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(post).toHaveBeenCalledOnce());
    expect(post).toHaveBeenCalledWith(
      "/apps/" + id + "/comments",
      expect.objectContaining({ body: "First\nSecond", quote: "blue" }),
      expect.anything(),
    );
  });

  it("posts a proposal and selected mention only to the version shown", async () => {
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    expect(get.mock.calls[0]?.[0]).toBe("/apps/" + id + "/comments?version_id=v1");
    writeComment(input, "Look @");
    await userEvent.click(await screen.findByRole("option", { name: "Mary" }));
    fireEvent.click(screen.getByRole("button", { name: "Suggest an edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Suggested text" }), {
      target: { value: "green" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Post" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/apps/" + id + "/comments",
        expect.objectContaining({
          version_id: "v1",
          quote: "blue",
          mentions: ["person"],
          body: "Look @Mary",
          replacement: "green",
        }),
        expect.anything(),
      ),
    );
  });
  it("binds an editor decision to the current revision and refreshes instead of overwriting typing", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "edit", comments: [note] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ ...draft, revision: 2 });
    const refresh = vi.fn();
    render(<AppReview {...props} draft={draft} refresh={refresh} />, { wrapper: wrapper() });
    fireEvent.click(await screen.findByRole("button", { name: "Use it" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(post.mock.calls[0]?.slice(0, 2)).toEqual([
      "/apps/" + id + "/comments/a/decision",
      { revision: 1, base_version_id: null, accept: true },
    ]);
  });
});

describe("Starting a private App", () => {
  it.each([
    ["Document", "text/markdown", ""],
    ["HTML", "text/html", "<!doctype html>"],
    ["Slides", "text/html", "Review deck"],
  ])("opens a %s in the editor after creation", async (label, type, content) => {
    const user = userEvent.setup();
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id });
    if (label === "Slides") useOnboardingStore.getState().openFlow("create-app");
    render(<CreateApp />, { wrapper: wrapper() });
    await user.click(screen.getByRole("button", { name: "New app" }));
    const form = within(screen.getByRole("dialog"));
    await user.click(form.getByRole("button", { name: label }));
    if (label === "Slides") await user.type(form.getByRole("textbox"), " Review deck ");
    await user.click(form.getByRole("button", { name: "New app" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(useOnboardingStore.getState().isOpen).toBe(false);
    expect(post).toHaveBeenCalledWith(
      "/apps/drafts",
      {
        title: label === "Slides" ? "Review deck" : label,
        media_type: type,
        content: content ? expect.stringContaining(content) : "",
      },
      expect.anything(),
    );
  });
  it("keeps a failed draft open and refuses a late creation response after an account switch", async () => {
    const request = Promise.withResolvers<{ id: string }>();
    const error = vi.spyOn(toast, "error");
    const post = vi.spyOn(apiClient, "post").mockImplementationOnce(() => request.promise);
    const generation = useAuthStore.getState().sessionGeneration;
    const { unmount } = render(<CreateApp />, { wrapper: wrapper() });
    try {
      fireEvent.click(screen.getByRole("button", { name: "New app" }));
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "New app" }));
      await waitFor(() => expect(post).toHaveBeenCalledOnce());
      act(() => useAuthStore.setState({ sessionGeneration: generation + 1 }));
      request.resolve({ id });
      await waitFor(() => expect(error).toHaveBeenCalledOnce());
      expect(screen.getByRole("dialog")).toBeVisible();
    } finally {
      unmount();
      useAuthStore.setState({ sessionGeneration: generation });
    }
  });
});

describe("Coediting", () => {
  it("reconnects after an initial failure and reports a refused publication without losing the draft", async () => {
    const published = vi.fn();
    const error = vi.spyOn(toast, "error");
    vi.spyOn(apiClient, "post")
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValueOnce(poll)
      .mockRejectedValueOnce(new ApiError(409, "Outdated"));
    const { result } = renderHook(() => useAppWorkspace(id, published), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.offline).toBe(true));
    expect(result.current.failure).toBeTruthy();
    act(() => {
      result.current.retry();
      result.current.refresh();
    });
    await waitFor(() => expect(result.current.text).toBe(draft.content));
    expect(result.current.failure).toBeNull();
    await act(() => result.current.publish());
    expect(error).toHaveBeenCalledOnce();
    expect(published).not.toHaveBeenCalled();
    expect(result.current.text).toBe(draft.content);
  });

  it("does not adopt an earlier account's poll after sign-out", async () => {
    const generation = useAuthStore.getState().sessionGeneration;
    const pending = Promise.withResolvers<typeof poll>();
    vi.spyOn(apiClient, "post")
      .mockImplementationOnce(() => pending.promise)
      .mockResolvedValue({ draft: null, editors: [] });
    const { result, unmount } = renderHook(() => useAppWorkspace(id, vi.fn()), {
      wrapper: wrapper(),
    });
    try {
      act(() => useAuthStore.setState({ sessionGeneration: generation + 1 }));
      await act(async () => {
        pending.resolve(poll);
        await pending.promise;
      });
      expect(result.current.draft).toBeNull();
      expect(result.current.text).toBe("");
    } finally {
      unmount();
      useAuthStore.setState({ sessionGeneration: generation });
    }
  });

  it("pauses on a server merge when more edits arrive during the request", async () => {
    vi.useFakeTimers();
    const post = vi.spyOn(apiClient, "post").mockResolvedValue(poll);
    const pending = Promise.withResolvers<Draft>();
    const put = vi.spyOn(apiClient, "put").mockImplementationOnce(() => pending.promise);
    const { result } = renderHook(() => useAppWorkspace(id, vi.fn()), { wrapper: wrapper() });
    await act(() => vi.advanceTimersByTimeAsync(1));
    act(() => result.current.setText("two"));
    await act(() => vi.advanceTimersByTimeAsync(650));
    act(() => result.current.setText("three"));
    const waiting = result.current.savedRevision();
    await act(() => vi.advanceTimersByTimeAsync(2500));
    expect(post).toHaveBeenCalledOnce();
    await act(async () => {
      pending.resolve({ ...draft, revision: 2, content: "two and another edit" });
      await pending.promise;
    });
    expect(await waiting).toBeNull();
    expect(await result.current.savedRevision()).toBeNull();
    expect(result.current.failure).toContain("changed");
    expect(result.current.text).toBe("three");
    expect(put).toHaveBeenCalledOnce();
  });

  it("does not autosave a stale working copy", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "post").mockResolvedValue({ ...poll, draft: { ...draft, outdated: true } });
    const put = vi.spyOn(apiClient, "put").mockResolvedValue({});
    const { result } = renderHook(() => useAppWorkspace(id, vi.fn()), { wrapper: wrapper() });
    await act(() => vi.advanceTimersByTimeAsync(1));
    act(() => result.current.setText("offline"));
    await act(() => vi.advanceTimersByTimeAsync(800));
    expect(put).not.toHaveBeenCalled();
    expect(result.current.dirty).toBe(true);
  });
  it("releases a pending review action if the editor unmounts before saving", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "post").mockResolvedValue(poll);
    const { result, unmount } = renderHook(() => useAppWorkspace(id, vi.fn()), {
      wrapper: wrapper(),
    });
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(await result.current.savedRevision()).toEqual(draft);
    act(() => result.current.setText("check before leaving"));
    const snapshot = result.current.savedRevision();
    unmount();
    expect(await snapshot).toBeNull();
  });
  it("saves sequentially, retaining new keystrokes while a save is in flight", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "post").mockResolvedValue(poll);
    const first = Promise.withResolvers<Draft>();
    const put = vi
      .spyOn(apiClient, "put")
      .mockImplementationOnce(() => first.promise)
      .mockResolvedValueOnce({ ...draft, content: "Three", revision: 3 });
    const { result } = renderHook(() => useAppWorkspace(id, vi.fn()), { wrapper: wrapper() });
    await act(() => vi.advanceTimersByTimeAsync(1));
    act(() => result.current.setText("Two"));
    await act(() => vi.advanceTimersByTimeAsync(650));
    expect(put).toHaveBeenCalledTimes(1);
    const outdated = result.current.savedRevision();
    act(() => result.current.setText("Three"));
    const current = result.current.savedRevision();
    await act(async () => {
      first.resolve({ ...draft, content: "Two", revision: 2 });
      await first.promise;
    });
    expect(result.current.text).toBe("Three");
    await act(() => vi.advanceTimersByTimeAsync(650));
    expect(await outdated).toBeNull();
    expect(await current).toEqual({ ...draft, content: "Three", revision: 3 });
    expect(put.mock.calls[1]?.[1]).toEqual({
      base_version_id: null,
      revision: 2,
      content: "Three",
    });
    expect(result.current.dirty).toBe(false);
  });
  it("guards in-app navigation during the debounce and allows an explicit discard", async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient, "post").mockResolvedValue(poll);
    const { result } = renderHook(() => useAppWorkspace(id, vi.fn()), { wrapper: wrapper() });
    await act(() => vi.advanceTimersByTimeAsync(1));
    act(() => result.current.setText("Unsaved"));
    const leave = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(leave));
    expect(leave).not.toHaveBeenCalled();
    await act(() => useUnsavedChangesStore.getState().answer("stay"));
    expect(result.current.text).toBe("Unsaved");
    act(() => useUnsavedChangesStore.getState().leave(leave));
    await act(() => useUnsavedChangesStore.getState().answer("discard"));
    expect(leave).toHaveBeenCalledOnce();
    expect(result.current.dirty).toBe(false);
  });

  it("keeps conflicting work for a copy, then discards data on access loss", async () => {
    vi.useFakeTimers();
    const post = vi
      .spyOn(apiClient, "post")
      .mockResolvedValueOnce(poll)
      .mockResolvedValueOnce({ draft: { ...draft, revision: 2, content: "Other" }, editors: [] })
      .mockRejectedValueOnce(new ApiError(404, "Gone"));
    vi.spyOn(apiClient, "put").mockRejectedValueOnce(new ApiError(409, "Overlap"));
    const { result } = renderHook(() => useAppWorkspace(id, vi.fn()), { wrapper: wrapper() });
    await act(() => vi.advanceTimersByTimeAsync(1));
    act(() => result.current.setText("Mine"));
    await act(() => vi.advanceTimersByTimeAsync(2700));
    expect(result.current.failure).toBeTruthy();
    expect(result.current.text).toBe("Mine");
    await act(() => result.current.publish());
    expect(post).toHaveBeenCalledTimes(2);
    await act(() => vi.advanceTimersByTimeAsync(2500));
    expect(result.current.draft).toBeNull();
    expect(result.current.text).toBe("");
  });
  it("keeps the phone toolbar compact and switches to source from the actions sheet", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    try {
      vi.spyOn(apiClient, "post").mockResolvedValue(poll);
      render(
        <AppWorkspace
          app={{
            id,
            title: "Notebook",
            current_version: null,
            can_edit: true,
            public_url: null,
            visibility: "org",
          }}

          onPublished={vi.fn()}
          initialQuote=""
          showDiscussion={false}
          threadId={null}
          backHref="/apps"
        />,
        { wrapper: wrapper() },
      );
      const controls = screen.getByRole("button", { name: "App controls" });
      await waitFor(() => expect(controls).toBeEnabled());
      expect(screen.getByRole("button", { name: "Comments" })).toBeVisible();
      expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled();
      expect(screen.queryByText("Source")).toBeNull();
      await userEvent.click(controls);
      const menu = within(screen.getByRole("menu"));
      expect(menu.getByText("Edit history")).toBeVisible();
      expect(menu.getByText("Share")).toBeVisible();
      expect(menu.getByText("Link data")).toBeVisible();
      await userEvent.click(menu.getByText("Source"));
      expect(screen.getByRole("textbox", { name: "Source" })).toHaveValue(draft.content);
    } finally {
      vi.mocked(usePhoneLayout).mockReturnValue(false);
    }
  });

  it("requires a separate confirmation to publish a saved draft", async () => {
    const pending = Promise.withResolvers<{ id: string }>();
    const post = vi
      .spyOn(apiClient, "post")
      .mockResolvedValueOnce(poll)
      .mockImplementationOnce(() => pending.promise);
    const done = vi.fn();
    render(
      <AppWorkspace
        app={{
          id,
          title: "Notebook",
          current_version: null,
          can_edit: true,
          public_url: null,
          visibility: "org",
        }}

        onPublished={done}
        initialQuote=""
        showDiscussion={false}
        threadId={null}
        backHref="/apps"
      />,
      { wrapper: wrapper() },
    );
    const publish = screen.getByRole("button", { name: "Publish changes" });
    await waitFor(() => expect(publish).toBeEnabled());
    fireEvent.click(publish);
    const confirm = within(await screen.findByRole("dialog"));
    expect(post).toHaveBeenCalledTimes(1);
    fireEvent.click(confirm.getByRole("button", { name: "Publish changes" }));
    expect(confirm.getByRole("button", { name: "Cancel" })).toBeDisabled();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(done).not.toHaveBeenCalled();
    pending.resolve({ id });
    await waitFor(() => expect(done).toHaveBeenCalledOnce());
    expect(post.mock.calls[1]?.slice(0, 2)).toEqual([
      "/apps/" + id + "/draft/publish",
      { revision: 1, base_version_id: null },
    ]);
  });
});
