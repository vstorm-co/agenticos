import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";
import { AnswerContext, type AnswerInfo } from "./answer-context";
import { initialValues, choice, redistribute } from "./answer-choice-model";
import { MarkdownContent } from "./markdown-content.impl";

const id = "820165d6-4601-4e31-b161-b129103bd876";
const conversationId = "2d995434-148d-47e3-8db4-9472b6f57643";
const scope = { conversationId, renderId: "temp-1", savedId: "saved-1" };
const user = {
  id: "user",
  email: "user@example.test",
  is_active: true,
  created_at: "2026-04-04T11:00:00Z",
};
const split = {
  type: "allocation",
  title: "Sprint",
  total: 40,
  unit: "h",
  items: [
    { label: "Design", value: 10 },
    { label: "Build", value: 22 },
    { label: "Test", value: 8 },
  ],
};
const pair = {
  type: "allocation",
  label: "Design",
  total: 40,
  unit: "h",
  value: 10,
  remainder: "Test",
};
const offers = {
  type: "offers",
  title: "Support",
  options: [
    { label: "Basic", price: "€10", detail: "Email" },
    { label: "Plus", price: "€20", detail: "Phone" },
  ],
};
const fence = (spec: object) => "~~~ui\n" + JSON.stringify(spec) + "\n~~~";
async function save() {
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  return screen.findByRole("menuitem", { name: "Save to Apps" });
}
const slider = (name: string) => screen.getByRole("slider", { name });
const move = (name: string, value: number) =>
  fireEvent.change(slider(name), { target: { value: String(value) } });

function fixture({ canCreate = true } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  for (const org of ["org", "other"])
    client.setQueryData(qk.organizations.permissions(org), {
      permissions: canCreate
        ? [{ permission: Perm.artifactsCreate, scope: "all" }]
        : [{ permission: Perm.artifactsEdit, scope: "own" }],
    });
  return function message(
    content: string,
    choiceScope: NonNullable<AnswerInfo["choiceScope"]> = scope,
    publishedApps?: AnswerInfo["publishedApps"],
  ) {
    return (
      <QueryClientProvider client={client}>
        <AnswerContext
          value={{ sources: [], messageId: choiceScope.renderId, choiceScope, publishedApps }}
        >
          <MarkdownContent conversationAnswer streaming={!choiceScope.savedId} content={content} />
        </AnswerContext>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: "org" });
  useAuthStore.setState({ user, isAuthenticated: true });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useAuthStore.setState({ user: null, isAuthenticated: false });
  useOrgStore.setState({ activeOrgId: null });
});

describe("choices in a conversation", () => {
  it("keeps all shares whole and the pool exact, including a trip to the maximum and back", () => {
    const post = vi.spyOn(apiClient, "post");
    render(fixture()(fence(split)));
    expect(screen.getAllByRole("slider")).toHaveLength(3);
    move("Design", 40);
    expect(slider("Build")).toHaveAttribute("aria-valuetext", "0 h");
    move("Design", 10);
    expect(slider("Build")).toHaveValue("22");
    expect(slider("Test")).toHaveValue("8");
    move("Build", 31);
    expect(slider("Design")).toHaveValue("5");
    expect(slider("Test")).toHaveValue("4");
    expect(post).not.toHaveBeenCalled();
    expect(redistribute([40, 0, 0], 0, 18)).toEqual([18, 11, 11]);
    expect(() => redistribute([40, 0, 0], 0, 4.2)).toThrow(RangeError);
    for (let i = 0; i < 8; i++) {
      const values = redistribute([0, 5, 0, 1, 1, 1, 1, 2], i, 7);
      expect(values.every((v) => Number.isSafeInteger(v) && v >= 0)).toBe(true);
      expect(values.reduce((a, b) => a + b, 0)).toBe(11);
      expect(values[i]).toBe(7);
    }
  });

  it("restores only the same account, organization, conversation, message and code fence", () => {
    const message = fixture();
    const content = fence(offers) + "\n\n" + fence(offers);
    const second = () => {
      const radio = screen.getAllByRole("radio", { name: /Plus/ })[1];
      if (!radio) throw new Error("Missing the second set of offers");
      return radio;
    };
    const { unmount } = render(message(content));
    fireEvent.click(second());
    unmount();
    const { rerender } = render(message(content));
    expect(second()).toBeChecked();
    expect(screen.getAllByRole("radio", { name: /Plus/ })[0]).not.toBeChecked();
    rerender(message(content, { ...scope, renderId: "m", savedId: "different" }));
    expect(second()).not.toBeChecked();
    rerender(message(content, { ...scope, conversationId: "another" }));
    expect(second()).not.toBeChecked();
    rerender(message(content));
    act(() => useAuthStore.setState({ user: { ...user, id: "another" } }));
    expect(second()).not.toBeChecked();
    act(() => useAuthStore.setState({ user }));
    expect(second()).toBeChecked();
    act(() => useOrgStore.setState({ activeOrgId: "other" }));
    expect(second()).not.toBeChecked();
    act(() => useOrgStore.setState({ activeOrgId: "org" }));
    expect(second()).toBeChecked();
  });

  it("waits for the saved id and writes only the values, including for an older two-share answer", () => {
    const message = fixture({ canCreate: false });
    const write = vi.spyOn(localStorage, "setItem");
    const { rerender, unmount } = render(message(fence(pair), { ...scope, savedId: undefined }));
    move("Design", 27);
    expect(write).not.toHaveBeenCalled();
    rerender(message(fence(pair)));
    expect(write).toHaveBeenCalledWith(expect.stringContaining("saved-1"), "[27,13]");
    unmount();
    render(message(fence(pair), { ...scope, renderId: scope.savedId }));
    expect(slider("Design")).toHaveValue("27");
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });

  it.each(["web", "ios", "android"] as const)(
    "keeps an unsaved offer selected as text and published apps change on %s",
    (platform) => {
      if (platform !== "web")
        vi.stubGlobal("__AGENTICOS_SHELL__", {
          platform,
          version: "1",
          window: "main",
          vibrancy: false,
        });
      const message = fixture();
      const write = vi.spyOn(localStorage, "setItem");
      const pending = { conversationId, renderId: scope.renderId };
      const replacementId = "7b41bada-7fb7-43ce-b175-f6375bbf0d7b";
      const original = `/apps/${id}?version=2`;
      const replacement = `/apps/${replacementId}`;
      const host = "http://localhost:3000";
      const content = fence(offers) + `\n\n[Dashboard](${host}${original})`;
      const offer = () => screen.getByRole("radio", { name: /Plus/ });
      const link = (name: string) => screen.getByRole("link", { name });
      const view = render(message(content, pending, [{ artifactId: id }]));
      expect(link("Dashboard")).toHaveAttribute(
        "href",
        platform === "web" ? host + original : original,
      );
      fireEvent.click(offer());
      expect(offer()).toBeChecked();

      // Each text delta rebuilds the list of apps published by this turn.
      const updated = content + `\n\n[Report](${host}${replacement})`;
      view.rerender(message(updated, pending, [{ artifactId: id }]));
      expect(link("Report")).toHaveAttribute("href", host + replacement);
      expect(offer()).toBeChecked();
      expect(write).not.toHaveBeenCalled();

      // Only the newly confirmed app should open locally, even without more text.
      const apps = [{ artifactId: replacementId }];
      view.rerender(message(updated, pending, apps));
      expect(link("Dashboard")).toHaveAttribute("href", host + original);
      expect(link("Report")).toHaveAttribute(
        "href",
        platform === "web" ? host + replacement : replacement,
      );
      expect(offer()).toBeChecked();
      expect(write).not.toHaveBeenCalled();
      view.rerender(message(updated, scope, apps));
      expect(write).toHaveBeenCalledWith(expect.stringContaining(scope.savedId), "[1]");
    },
  );

  it("remembers a table's order per message and resets it on the third click", () => {
    const message = fixture();
    const rows = "| Task | Hours |\n| --- | ---: |\n| A | 12 |\n| B | 8 |";
    const hours = () => screen.getByRole("columnheader", { name: "Hours" });
    const first = () => screen.getAllByRole("cell")[0]?.textContent;
    const { unmount } = render(message(rows));
    expect(first()).toBe("A");
    fireEvent.click(hours());
    expect(first()).toBe("B");
    unmount();
    const second = render(message(rows));
    expect(first()).toBe("B");
    expect(hours()).toHaveAttribute("aria-sort", "ascending");
    second.rerender(message(rows + "\n| C | 2 |"));
    expect(first()).toBe("C");
    fireEvent.click(hours());
    expect(hours()).toHaveAttribute("aria-sort", "descending");
    expect(first()).toBe("A");
    second.rerender(message(rows, { ...scope, renderId: "next", savedId: "next" }));
    expect(hours()).not.toHaveAttribute("aria-sort");
    second.rerender(message(rows));
    expect(hours()).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(hours());
    expect(hours()).not.toHaveAttribute("aria-sort");
    second.unmount();
    render(message(rows));
    expect(hours()).not.toHaveAttribute("aria-sort");
    expect(first()).toBe("A");
  });

  it("keeps the active tab separately from the interactive values and other previews", () => {
    const message = fixture();
    const content = fence(split) + "\n\n" + fence(offers);
    function tab(name: string, index = 0) {
      const button = screen.getAllByRole("button", { name })[index];
      if (!button) throw new Error("Missing preview tab");
      return button;
    }
    const { unmount } = render(message(content));
    move("Design", 19);
    fireEvent.click(tab("Code"));
    unmount();
    render(message(content));
    expect(tab("Code")).toHaveAttribute("aria-pressed", "true");
    expect(tab("Code", 1)).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(tab("Preview"));
    expect(slider("Design")).toHaveValue("19");
  });

  it("retains the selection in memory and warns if storage is blocked", () => {
    const denied = () => {
      throw new DOMException("Denied", "SecurityError");
    };
    const warn = vi.spyOn(toast, "warning").mockReturnValue(0);
    vi.spyOn(localStorage, "getItem").mockImplementation(denied);
    vi.spyOn(localStorage, "setItem").mockImplementation(denied);
    render(fixture()(fence(split)));
    move("Design", 9);
    expect(slider("Design")).toHaveValue("9");
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("device"), expect.anything());
  });

  it("ignores an invalid, out-of-range or outdated preference", () => {
    const spec = choice.parse(split);
    for (const text of ["{", "true", "[-1,39,2]", "[10,20,11]", "[40]", "[0.5,19.5,20]"]) {
      expect(initialValues(spec, text)).toEqual([10, 22, 8]);
    }
    expect(initialValues(choice.parse(offers), "[2]")).toEqual([]);
  });

  it.each([
    { ...split, total: 42 },
    { ...split, items: [...split.items, { label: "Design", value: 0 }] },
    { ...offers, options: [{ label: "Only" }] },
    { ...offers, options: [{ label: "OK" }, { label: "Buy", url: "https://example.test" }] },
    { ...offers, options: [{ label: "Same" }, { label: "Same" }] },
  ])("keeps unsupported or inconsistent blocks as source %j", (spec) => {
    const { container } = render(fixture()(fence(spec)));
    expect(container.querySelector("pre")).toBeVisible();
    expect(container.querySelector("input")).toBeNull();
  });

  it("saves only the chosen offer in a private Markdown draft and links back to the chat", async () => {
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ id });
    render(fixture()(fence(offers)));
    expect(screen.queryByText("Private draft")).toBeNull();
    expect(screen.queryByText("Save to Apps")).toBeNull();
    expect(await save()).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Escape}");
    fireEvent.click(screen.getByRole("radio", { name: /Plus/ }));
    expect(post).not.toHaveBeenCalled();
    await userEvent.click(await save());
    const link = await screen.findByRole("link", { name: "Open draft" });
    expect(link).toHaveAttribute("href", `/apps/${id}?returnTo=%2Fchat%3Fid%3D${conversationId}`);
    expect(post).toHaveBeenCalledExactlyOnceWith(
      "/apps/drafts",
      {
        title: "Support",
        media_type: "text/markdown",
        content: "# Support\n\n## Plus\n\n**€20**\n\nPhone",
      },
      { organizationId: "org" },
    );
    fireEvent.click(screen.getByRole("radio", { name: /Basic/ }));
    expect(await save()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("preserves current amounts, escapes Markdown and allows an explicit retry", async () => {
    const post = vi
      .spyOn(apiClient, "post")
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ id });
    render(fixture()(fence({ ...split, title: "![x](https://img)\n# H" })));
    move("Design", 40);
    await userEvent.click(await save());
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(post).toHaveBeenCalledTimes(1);
    await userEvent.click(await save());
    await screen.findByRole("link", { name: "Open draft" });
    expect(post).toHaveBeenLastCalledWith(
      "/apps/drafts",
      expect.objectContaining({
        content:
          "# \\!\\[x\\]\\(https://img\\) \\# H\n\n**40 h**\n\n- Design · **40 h**\n- Build · **0 h**\n- Test · **0 h**",
      }),
      expect.anything(),
    );
  });

  it("does not display another session’s late response as a successful save", async () => {
    const post = vi.spyOn(apiClient, "post").mockImplementation(async () => {
      useAuthStore.setState((state) => ({ sessionGeneration: state.sessionGeneration + 1 }));
      return { id };
    });
    render(fixture()(fence(split)));
    await userEvent.click(await save());
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open draft" })).toBeNull();
  });
});
