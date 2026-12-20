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
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { levelOptions, shareInput } from "@/components/sharing/grants";
import { useAppWorkspace, type Draft } from "@/hooks/use-app-workspace";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { changedText } from "./app-history";
import { AppReview, parseSuggestions } from "./app-review";
import { compileValues, readLinks } from "./app-values";
import { AppWorkspace } from "./app-workspace";
import { createDeck, parseDeck } from "./slide-format";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/sharing/sharing-panel", () => ({ SharingPanel: () => null }));
vi.mock("@/hooks/use-members", () => ({
  useMembers: () => ({ members: [{ user_id: "person", full_name: "Mary" }] }),
}));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({
    agents: [
      {
        id: "editor",
        name: "Proofreader",
        slug: "proofreader",
        status: "published",
        can_run: true,
      },
    ],
  }),
}));
vi.mock("./document-editor", () => ({ DocumentEditor: () => null }));
vi.mock("./slide-editor", () => ({ SlideEditor: () => null }));
vi.mock("./html-editor", () => ({ HtmlEditor: () => null }));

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
  it("only offers comment access for Apps and sends it separately from the grant level", () => {
    expect(levelOptions("artifact", { mayGrantEditData: false }).map((o) => o.value)).toEqual([
      "read",
      "read_discussion",
      "comment",
      "edit",
    ]);
    expect(
      levelOptions("agent", { mayGrantEditData: false }).some((o) => o.value === "comment"),
    ).toBe(false);
    expect(shareInput({ kind: "user", id }, "comment")).toEqual({
      subject_user_id: id,
      level: "read",
      discussion: "comment",
    });
    expect(shareInput({ kind: "group", id }, "read_discussion")).toEqual({
      subject_group_id: id,
      level: "read",
      discussion: "view",
    });
    expect(shareInput({ kind: "user", id }, "edit")).not.toHaveProperty("discussion");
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
    body: "Suggest green",
    quote: "blue",
    replacement: "green",
    resolved: false,
    parent_id: null,
    agent_id: null,
    decision: null,
  };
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
      expect(container.querySelector("[data-linked]")).toHaveTextContent("Second");
      expect(notes[0]?.id).toBe("a");
    } finally {
      vi.mocked(usePhoneLayout).mockReturnValue(false);
    }
  });

  it("keeps read-only discussions read-only", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ access: "view", comments: [note] });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    expect(await screen.findByText("Suggest green")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });
  it("posts a proposal and selected mention only to the version shown", async () => {
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ access: "comment", comments: [] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id: "created" });
    render(<AppReview {...props} />, { wrapper: wrapper() });
    const input = await screen.findByRole("textbox", { name: "Add a comment" });
    expect(get.mock.calls[0]?.[0]).toBe("/apps/" + id + "/comments?version_id=v1");
    fireEvent.change(input, { target: { value: "Look @" } });
    fireEvent.click(await screen.findByText("Mary"));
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
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(post.mock.calls[0]?.slice(0, 2)).toEqual([
      "/apps/" + id + "/comments/a/decision",
      { revision: 1, base_version_id: null, accept: true },
    ]);
  });
});

describe("Coediting", () => {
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
    act(() => result.current.setText("Three"));
    await act(async () => {
      first.resolve({ ...draft, content: "Two", revision: 2 });
      await first.promise;
    });
    expect(result.current.text).toBe("Three");
    await act(() => vi.advanceTimersByTimeAsync(650));
    expect(put.mock.calls[1]?.[1]).toEqual({
      base_version_id: null,
      revision: 2,
      content: "Three",
    });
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
            may_grant_edit_data: false,
          }}
          onClose={vi.fn()}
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
          may_grant_edit_data: false,
        }}
        onClose={vi.fn()}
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
